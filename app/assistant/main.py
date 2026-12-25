import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from opentelemetry import trace

from . import cache, db, hr, knowledge, llm, policy, retrieval, telemetry
from .prompt import build_messages
from .schemas import AskRequest, AskResponse, DocumentRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("assistant")


@asynccontextmanager
async def lifespan(_: FastAPI):
    telemetry.setup()
    db.init()
    knowledge.seed()
    yield


app = FastAPI(title="Vereda RH - assistente", lifespan=lifespan)


@app.exception_handler(RequestValidationError)
def invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
    """O 422 padrão devolve o texto recebido, e um texto que nem é Unicode válido quebraria a própria resposta."""
    return JSONResponse({"detail": [{k: e[k] for k in ("type", "loc", "msg")} for e in error.errors()]}, 422)


def require_tenant(tenant_id: str | None) -> str:
    if not tenant_id:
        raise HTTPException(status_code=401, detail="tenant não identificado")
    return tenant_id


def require_hr(role: str | None) -> None:
    if role != "hr":
        raise HTTPException(status_code=403, detail="apenas o RH da empresa pode gerenciar documentos")


def require_storable(text: str) -> str:
    """O caractere nulo passa pelo JSON, mas não cabe num texto do banco."""
    if "\0" in text:
        raise HTTPException(status_code=422, detail="o texto tem um caractere inválido")
    return text


def parse_model_output(text: str) -> tuple[str, list[str]]:
    try:
        data = json.loads(text)
        return str(data["answer"]), [str(s) for s in data.get("sources", [])]
    except (ValueError, KeyError, TypeError):
        return text, []


@app.get("/health")
def health():
    return {"status": "ok"}


def answer(tenant_id: str, employee_id: str | None, question: str) -> tuple[dict, str]:
    """Devolve a resposta e a origem dela."""
    # Resposta com dado do colaborador não serve a outra pessoa nem à mesma pessoa amanhã: não lê nem grava cache.
    personal = bool(employee_id) and hr.is_personal(question)
    scope = cache.scope(tenant_id, knowledge.version(tenant_id))
    if personal:
        cache.skip("pergunta pessoal")
    else:
        cached = cache.get_exact(scope, question)
        if cached is not None:
            return cached, "exact_cache"

    embedding = llm.embed([question])[0]
    if not personal:
        cached = cache.get_semantic(scope, embedding)
        if cached is not None:
            return cached, "semantic_cache"

    employee = hr.get_employee(tenant_id, employee_id) if personal else None
    chunks = retrieval.search(tenant_id, embedding)
    messages, blocked = build_messages(tenant_id, question, chunks, employee)
    if blocked:
        log.warning("contexto: política barrou tenant=%s fontes=%s", tenant_id, blocked)
        trace.get_current_span().set_attribute("app.context.blocked", ", ".join(blocked))
    text, cited = parse_model_output(llm.chat(messages))

    titles = {c["doc_id"]: c["title"] for c in chunks}
    sources = [{"document_id": doc_id, "title": titles[doc_id]} for doc_id in dict.fromkeys(cited)
               if doc_id in titles]
    response = {"answer": text, "sources": sources}

    if not personal:
        cache.put_exact(tenant_id, scope, question, response)
        cache.put_semantic(tenant_id, scope, question, embedding, response)
    return response, "model"


@app.post("/ask", response_model=AskResponse)
def ask(body: AskRequest,
        x_tenant_id: str | None = Header(default=None),
        x_employee_id: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    question = require_storable(body.question)

    with telemetry.tracer.start_as_current_span("ask") as span:
        span.set_attribute("app.tenant_id", tenant_id)
        span.set_attribute("app.employee_id", x_employee_id or "")
        telemetry.set_content(span, "app.question", question)
        response, origin = answer(tenant_id, x_employee_id, question)
        span.set_attribute("app.origin", origin)
        telemetry.set_content(span, "app.answer", response["answer"])
        return {**response, "origin": origin}


@app.get("/admin/documents")
def list_documents(x_tenant_id: str | None = Header(default=None), x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    return knowledge.list_documents(tenant_id)


@app.post("/admin/documents")
def publish_document(body: DocumentRequest,
                     x_tenant_id: str | None = Header(default=None),
                     x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    try:
        summary = knowledge.publish(tenant_id, body.doc_id, body.title, body.content)
    except policy.Rejected as e:
        log.warning("publicação recusada tenant=%s doc=%s: %s", tenant_id, body.doc_id, e)
        raise HTTPException(status_code=422, detail=f"documento recusado: {e}") from e
    return {"doc_id": body.doc_id, "reindex": summary}


@app.delete("/admin/documents/{doc_id}")
def revoke_document(doc_id: str,
                    x_tenant_id: str | None = Header(default=None),
                    x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    summary = knowledge.revoke(tenant_id, doc_id)
    if summary is None:
        raise HTTPException(status_code=404, detail="documento não encontrado")
    return {"doc_id": doc_id, "reindex": summary}
