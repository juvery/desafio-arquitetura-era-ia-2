"""Cache de respostas: exato (chave por escopo e pergunta) e semântico (pgvector, dentro do escopo).

O escopo reúne tudo de que uma resposta de política depende além da pergunta. Duas perguntas só podem
compartilhar resposta quando o escopo é o mesmo. Resposta com dado do colaborador não passa por aqui.
"""

import hashlib
import json
import re

import psycopg
from psycopg.types.json import Jsonb

from . import config, db, prompt, telemetry


def scope(tenant_id: str, base_version: int) -> str:
    """Empresa, versão da base de documentos, dia (o modelo recebe a data atual) e versão do prompt e do modelo."""
    parts = [tenant_id, base_version, prompt.today(), prompt.FINGERPRINT]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def purge(conn: psycopg.Connection, tenant_id: str) -> None:
    """Apaga as respostas derivadas da base antiga. O escopo já impede que sejam servidas; aqui elas somem."""
    conn.execute("DELETE FROM answer_cache WHERE tenant_id = %s", (tenant_id,))
    conn.execute("DELETE FROM semantic_cache WHERE tenant_id = %s", (tenant_id,))


def normalize(question: str) -> str:
    return re.sub(r"\s+", " ", question).strip().lower()


def exact_key(scope: str, question: str) -> str:
    return hashlib.sha256(f"{scope}\n{normalize(question)}".encode()).hexdigest()


def skip(reason: str) -> None:
    """Deixa no trace que o cache não foi consultado, e por quê."""
    with telemetry.tracer.start_as_current_span("cache.skip") as span:
        span.set_attribute("app.cache.skip_reason", reason)


def get_exact(scope: str, question: str) -> dict | None:
    with telemetry.tracer.start_as_current_span("cache.exact") as span:
        with db.connect() as conn:
            row = conn.execute("SELECT response FROM answer_cache WHERE cache_key = %s",
                               (exact_key(scope, question),)).fetchone()
        span.set_attribute("app.cache.hit", row is not None)
    return row[0] if row else None


def put_exact(tenant_id: str, scope: str, question: str, response: dict) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO answer_cache (cache_key, tenant_id, question, response) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (cache_key) DO UPDATE SET response = EXCLUDED.response, created_at = NOW()",
            (exact_key(scope, question), tenant_id, question, Jsonb(response)),
        )


def get_semantic(scope: str, embedding: list[float]) -> dict | None:
    vector = db.vector_literal(embedding)
    with telemetry.tracer.start_as_current_span("cache.semantic") as span:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
                "WHERE scope = %s ORDER BY embedding <=> %s::vector LIMIT 1",
                (vector, scope, vector),
            ).fetchone()
        hit = row is not None and row[1] >= config.SEMANTIC_CACHE_THRESHOLD
        span.set_attribute("app.cache.hit", hit)
        if row:
            span.set_attribute("app.cache.similarity", float(row[1]))
    return row[0] if hit else None


def put_semantic(tenant_id: str, scope: str, question: str, embedding: list[float], response: dict) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO semantic_cache (tenant_id, scope, question, embedding, response) "
            "VALUES (%s, %s, %s, %s::vector, %s)",
            (tenant_id, scope, question, db.vector_literal(embedding), Jsonb(response)))
