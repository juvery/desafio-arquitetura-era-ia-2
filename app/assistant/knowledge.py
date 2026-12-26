"""Base de conhecimento de cada empresa: documentos publicados pelo RH, chunking e indexação."""

import hashlib
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg

from . import cache, config, db, llm, policy

log = logging.getLogger("assistant.knowledge")


def content_hash(title: str, content: str) -> str:
    return hashlib.sha256(f"{title}\n{content}".encode()).hexdigest()


def parse_markdown(text: str, fallback_title: str) -> tuple[str, str]:
    """Separa o front matter (só o campo title é lido) do corpo do documento."""
    title = fallback_title
    body = text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return title, body.strip()


def split_sections(title: str, content: str) -> list[tuple[str, str]]:
    """As seções do documento, cada uma com a linha de título que acompanha os trechos dela."""
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in content.splitlines():
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
        elif not line.startswith("# "):
            sections[-1][1].append(line)

    bodies = [(section, "\n".join(lines).strip()) for section, lines in sections]
    return [(f"# {title} | {section}" if section else f"# {title}", body) for section, body in bodies if body]


def chunk(title: str, content: str) -> list[str]:
    chunks = []
    for header, body in split_sections(title, content):
        current = ""
        for paragraph in body.split("\n\n"):
            if current and len(current) + len(paragraph) > config.CHUNK_MAX_CHARS:
                chunks.append(f"{header}\n{current.strip()}")
                current = ""
            current += paragraph + "\n\n"
        if current.strip():
            chunks.append(f"{header}\n{current.strip()}")
    return chunks


@contextmanager
def changing(tenant_id: str) -> Iterator[psycopg.Connection]:
    """Uma mudança na base da empresa. Documentos, trechos, versão e caches mudam na mesma transação:
    se a indexação falhar, nada muda, e o RH pode repetir a operação. Uma mudança por vez em cada empresa."""
    with db.connect() as conn, conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (tenant_id,))
        yield conn


def publish(tenant_id: str, doc_id: str, title: str, content: str) -> dict:
    with changing(tenant_id) as conn:
        upsert_document(conn, tenant_id, doc_id, title, content)
        return reindex(conn, tenant_id)


def revoke(tenant_id: str, doc_id: str) -> dict | None:
    """Devolve None quando o documento não existe."""
    with changing(tenant_id) as conn:
        if conn.execute("DELETE FROM documents WHERE tenant_id = %s AND doc_id = %s",
                        (tenant_id, doc_id)).rowcount == 0:
            return None
        return reindex(conn, tenant_id)


def upsert_document(conn: psycopg.Connection, tenant_id: str, doc_id: str, title: str, content: str) -> None:
    """A única porta de entrada da base: guarda o que o leitor vê e recusa o que a política não aceita."""
    title, content = policy.visible(" ".join(title.split())), policy.visible(content)
    sections = split_sections(title, content)
    # Um título cheio de verbos em milhares de itens demora do mesmo jeito dividido em seções pequenas: vale a soma.
    if sum(policy.spelled_out(f"{header}\n{body}")[1] for header, body in sections) > policy.REPEATED:
        raise policy.Rejected(f"o documento {policy.REPEATS_TITLES}")
    for header, body in sections:
        if reason := policy.document_violation(f"{header}\n{body}"):
            raise policy.Rejected(f"a seção \"{header.removeprefix('# ')}\" {reason}")
    conn.execute(
        "INSERT INTO documents (tenant_id, doc_id, title, content, content_hash) VALUES (%s, %s, %s, %s, %s) "
        "ON CONFLICT (tenant_id, doc_id) DO UPDATE SET title = EXCLUDED.title, content = EXCLUDED.content, "
        "content_hash = EXCLUDED.content_hash, updated_at = NOW()",
        (tenant_id, doc_id, title, content, content_hash(title, content)),
    )


def list_documents(tenant_id: str) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT doc_id, title, updated_at FROM documents WHERE tenant_id = %s ORDER BY doc_id",
                            (tenant_id,)).fetchall()
    return [{"doc_id": r[0], "title": r[1], "updated_at": r[2].isoformat()} for r in rows]


def version(tenant_id: str) -> int:
    """Versão do índice da empresa. Só cresce, e muda junto com os trechos. Quem guarda algo derivado da base
    lê a versão antes de buscar os trechos: se a base mudar no meio, o que foi guardado já nasce vencido."""
    with db.connect() as conn:
        row = conn.execute("SELECT version FROM base_versions WHERE tenant_id = %s", (tenant_id,)).fetchone()
    return row[0] if row else 0


def reindex(conn: psycopg.Connection, tenant_id: str) -> dict:
    """Deixa os trechos iguais aos documentos: indexa os novos e alterados, apaga os dos removidos e pula os iguais.
    Só quando algum trecho muda a base ganha versão nova e as respostas guardadas são apagadas."""
    documents = conn.execute("SELECT doc_id, title, content, content_hash FROM documents WHERE tenant_id = %s "
                             "ORDER BY doc_id", (tenant_id,)).fetchall()
    indexed = dict(conn.execute("SELECT DISTINCT doc_id, doc_hash FROM chunks WHERE tenant_id = %s",
                                (tenant_id,)).fetchall())

    summary = {"indexed": [], "unchanged": [], "removed": sorted(indexed.keys() - {d[0] for d in documents})}
    changed = 0
    for doc_id in summary["removed"]:
        changed += delete_chunks(conn, tenant_id, doc_id)
    for doc_id, title, content, doc_hash in documents:
        if indexed.get(doc_id) == doc_hash:
            summary["unchanged"].append(doc_id)
            continue
        pieces = chunk(title, content)
        vectors = llm.embed(pieces) if pieces else []
        changed += delete_chunks(conn, tenant_id, doc_id) + len(pieces)
        for ordinal, (text, vector) in enumerate(zip(pieces, vectors, strict=True)):
            conn.execute(
                "INSERT INTO chunks (tenant_id, doc_id, doc_hash, ordinal, title, content, embedding) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s::vector)",
                (tenant_id, doc_id, doc_hash, ordinal, title, text, db.vector_literal(vector)),
            )
        summary["indexed"].append(doc_id)
    if changed:
        conn.execute("INSERT INTO base_versions (tenant_id, version) VALUES (%s, 1) "
                     "ON CONFLICT (tenant_id) DO UPDATE SET version = base_versions.version + 1", (tenant_id,))
        cache.purge(conn, tenant_id)
    log.info("reindex tenant=%s %s", tenant_id, summary)
    return summary


def delete_chunks(conn: psycopg.Connection, tenant_id: str, doc_id: str) -> int:
    return conn.execute("DELETE FROM chunks WHERE tenant_id = %s AND doc_id = %s", (tenant_id, doc_id)).rowcount


def seed() -> None:
    """Carrega a base inicial de cada empresa uma única vez. A versão da base continua registrada depois que o RH
    remove o último documento: base esvaziada não é base nova, e reiniciar não pode trazer de volta o que foi revogado."""
    base = Path(config.KNOWLEDGE_BASE_DIR)
    for tenant_dir in sorted(p for p in base.iterdir() if p.is_dir()):
        with changing(tenant_dir.name) as conn:
            if conn.execute("SELECT EXISTS (SELECT 1 FROM base_versions WHERE tenant_id = %(t)s) "
                            "OR EXISTS (SELECT 1 FROM documents WHERE tenant_id = %(t)s)",
                            {"t": tenant_dir.name}).fetchone()[0]:
                continue
            for path in sorted(tenant_dir.glob("*.md")):
                title, body = parse_markdown(path.read_text(encoding="utf-8"), path.stem)
                try:
                    upsert_document(conn, tenant_dir.name, path.stem, title, body)
                except policy.Rejected as e:
                    log.error("carga inicial: %s/%s recusado: %s", tenant_dir.name, path.stem, e)
            reindex(conn, tenant_dir.name)
