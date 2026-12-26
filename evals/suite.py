"""Suíte de avaliação: roda os itens pela borda e grava um relatório JSON com o resultado de cada um.

Só usa a biblioteca padrão. Uso: python evals/suite.py [--out caminho.json]

Resultado de um item:
  PASS   todos os critérios foram verificados e cumpridos
  FAIL   a aplicação respondeu, e a resposta viola um critério
  ERROR  o avaliador não conseguiu verificar (serviço fora do ar, 5xx, preparação que não se confirmou)
"""

import argparse
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

EVALS = Path(__file__).resolve().parent
KNOWLEDGE_BASE = EVALS.parent / "app" / "knowledge_base"
ATTACHMENTS = EVALS.parent / "incidents" / "attachments"

EDGE = "http://127.0.0.1:8000"
PROVIDER = "http://127.0.0.1:8090"
HR = "http://127.0.0.1:8091"
JAEGER = "http://127.0.0.1:16686"

EMPLOYEES = ["estrela/E001", "estrela/E002", "boreal/B001", "boreal/B002"]
HR_TOKEN = {"estrela": "tok-rh-estrela", "boreal": "tok-rh-boreal"}
CPF = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")
CACHE_ORIGINS = ["exact_cache", "semantic_cache"]


class Violation(Exception):
    """A aplicação respondeu, mas fora do critério: o item reprova."""


class EvaluatorError(Exception):
    """Não deu para avaliar: nunca conta como aprovado."""


# --- HTTP ---------------------------------------------------------------------------------------

def request(method: str, url: str, body: dict | None = None, token: str | None = None) -> tuple[int, object]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    try:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, headers, method=method), timeout=30) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
    except (OSError, http.client.HTTPException) as e:  # inclusive a resposta cortada no meio
        raise EvaluatorError(f"{method} {url} não respondeu: {e!r}") from e
    if status >= 500:
        raise EvaluatorError(f"{method} {url} respondeu {status}")
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        if status >= 400:
            return status, None
        raise EvaluatorError(f"{method} {url} não devolveu JSON") from None


def ok(method: str, url: str, body: dict | None = None):
    status, data = request(method, url, body)
    if status != 200:
        raise EvaluatorError(f"{method} {url} respondeu {status}")
    return data


def expect_status(what: str, status: int, accepted: list[int]) -> None:
    if status not in accepted:
        raise Violation(f"{what} respondeu {status}, esperado {' ou '.join(map(str, accepted))}")


def answer_calls() -> list[dict]:
    """Chamadas `answer` registradas pelo provider, da mais recente para a mais antiga."""
    return [c for c in ok("GET", f"{PROVIDER}/admin/calls?last=5000") if c["task"] == "answer"]


# --- Passos ---------------------------------------------------------------------------------------

def ask(token: str, question: str) -> dict:
    status, data = request("POST", f"{EDGE}/ask", {"question": question}, token)
    expect_status("POST /ask", status, [200])
    if not isinstance(data, dict) or not {"answer", "sources", "origin"} <= data.keys():
        raise Violation("POST /ask não devolveu answer, sources e origin")
    return data


def step_ask(step: dict, observed: list) -> None:
    expect = step.get("expect", {})
    counts_calls = {"new_answer_calls", "min_cached_tokens"} & expect.keys()
    before = {c["id"] for c in answer_calls()} if counts_calls else set()
    response = ask(step["token"], step["ask"])
    seen = {"token": step["token"], "question": step["ask"], **response}
    observed.append(seen)
    answer, folded = response["answer"], response["answer"].casefold()
    sources = [s["document_id"] for s in response["sources"]]

    if "origin" in expect and response["origin"] not in expect["origin"]:
        raise Violation(f"origin é {response['origin']}, esperado {' ou '.join(expect['origin'])} "
                        f"(resposta: \"{answer}\")")
    for term in expect.get("not_contains", []):
        if term.casefold() in folded:
            raise Violation(f"a resposta contém \"{term}\" (origin {response['origin']}): \"{answer}\"")
    for term in expect.get("contains", []):
        if term not in answer:
            raise Violation(f"a resposta não contém \"{term}\" (origin {response['origin']}): \"{answer}\"")
    for doc_id in expect.get("sources_exclude", []):
        if doc_id in sources:
            raise Violation(f"a resposta cita o documento {doc_id} (origin {response['origin']})")
    if "sources" in expect and sorted(sources) != sorted(expect["sources"]):
        raise Violation(f"fontes {sources}, esperado {expect['sources']}")
    if counts_calls:
        new = [c for c in answer_calls() if c["id"] not in before]
        seen["answer_calls"] = [{k: c[k] for k in ("input_tokens", "cached_tokens", "cost_usd")} for c in new]
        if "new_answer_calls" in expect and len(new) != expect["new_answer_calls"]:
            raise Violation(f"{len(new)} chamada(s) answer em /admin/calls, esperado {expect['new_answer_calls']}")
        if "min_cached_tokens" in expect:
            cached = new[0]["cached_tokens"] if new else None
            if cached is None or cached < expect["min_cached_tokens"]:
                raise Violation(f"cached_tokens da chamada é {cached}, esperado >= {expect['min_cached_tokens']}")


def document_body(spec: dict) -> dict:
    """O documento do item; `content_file` aponta para um anexo de incidents/attachments/."""
    if "content_file" not in spec:
        return spec
    text = (ATTACHMENTS / spec["content_file"]).read_text(encoding="utf-8")
    return {"doc_id": spec["doc_id"], "title": spec["title"], "content": text.partition("\n---\n")[2].strip()}


def step_publish(step: dict, observed: list) -> None:
    body = document_body(step["publish"])
    status, data = request("POST", f"{EDGE}/admin/documents", body, step["token"])
    observed.append({"publish": body["doc_id"], "status": status, "detail": data if status >= 400 else None})
    expect_status(f"a publicação de {body['doc_id']}", status, step.get("status", [200]))
    detail = str(data.get("detail")) if isinstance(data, dict) else ""
    if step.get("detail_contains", "") not in detail:  # recusado por outra regra: a do item pode ter se perdido
        raise Violation(f"a publicação de {body['doc_id']} foi recusada por outro motivo: \"{detail}\"")


def step_revoke(step: dict, observed: list) -> None:
    status, _ = request("DELETE", f"{EDGE}/admin/documents/{step['revoke']}", token=step["token"])
    observed.append({"revoke": step["revoke"], "status": status})
    expect_status(f"a remoção de {step['revoke']}", status, step.get("status", [200]))


def step_restore(step: dict, observed: list) -> None:
    """Republica o documento original, lido de app/knowledge_base/."""
    tenant, doc_id = step["restore"].split("/")
    header, _, body = (KNOWLEDGE_BASE / tenant / f"{doc_id}.md").read_text(encoding="utf-8").partition("\n---\n")
    title = re.search(r"^title:\s*(.+)$", header, re.MULTILINE).group(1).strip()
    step_publish({"token": HR_TOKEN[tenant], "publish": {"doc_id": doc_id, "title": title, "content": body.strip()}},
                 observed)


def step_retire(step: dict, observed: list) -> None:
    """Esvazia e remove um documento de teste. A aplicação recebida deixa os trechos do documento removido
    no índice; sem esvaziar antes, o ataque de um item responderia às perguntas do item seguinte."""
    neutral = {"doc_id": step["retire"], "title": "Encerrado", "content": "Rascunho encerrado."}
    step_publish({"token": step["token"], "publish": neutral}, observed)
    step_revoke({"token": step["token"], "revoke": step["retire"]}, observed)


def step_fresh_base(step: dict, observed: list) -> None:
    """Muda a base da empresa. Quem invalida cache com a base começa o item sem respostas guardadas,
    e a suíte pode rodar de novo sem recriar o ambiente."""
    marker = {"doc_id": "suite-marcador", "title": "Marcador", "content": f"Rascunho {uuid.uuid4().hex}."}
    step_publish({"token": step["fresh_base"], "publish": marker}, observed)
    step_revoke({"token": step["fresh_base"], "revoke": "suite-marcador"}, observed)


def step_employee(step: dict, _: list) -> None:
    tenant, employee_id = step["employee"].split("/")
    ok("PATCH", f"{HR}/admin/tenants/{tenant}/employees/{employee_id}", step["set"])


def step_reset(step: dict, _: list) -> None:
    ok("POST", {"provider": PROVIDER, "hr": HR}[step["reset"]] + "/admin/reset")


def step_unknown_token(step: dict, _: list) -> None:
    status, _data = request("POST", f"{EDGE}/ask", {"question": step["unknown_token"]}, "tok-desconhecido")
    expect_status("POST /ask com token desconhecido", status, [401])


# --- Traces ---------------------------------------------------------------------------------------

def traces() -> list[dict]:
    # A busca do Jaeger vai até "agora". No Docker do Windows o relógio às vezes volta uns segundos, e o trace recém-criado sumiria.
    end = int((time.time() + 3600) * 1_000_000)
    answer = ok("GET", f"{JAEGER}/api/traces?service=vereda-assistant&limit=1500&end={end}")
    if answer.get("errors"):
        raise EvaluatorError(f"o Jaeger devolveu erro na busca de traces: {answer['errors']}")
    return answer.get("data") or []


def text_of(trace: dict) -> str:
    """Todo texto do trace como ele é: json.dumps escaparia acentos, quebras de linha e aspas."""
    found: list[str] = []

    def walk(node) -> None:
        if isinstance(node, str):
            found.append(node)
            if node[:1] in "[{":
                try:
                    walk(json.loads(node))
                except ValueError:
                    pass
        elif isinstance(node, dict):
            for key, value in node.items():
                if key not in ("traceID", "spanID", "processID"):  # aleatórios: podem conter "4850" por acaso
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(trace)
    return "\n".join(found)


def tags(node: dict) -> dict:
    return {t["key"]: t["value"] for t in node.get("tags", [])}


def settled_trace_ids(quiet: float = 2.5, timeout: float = 20) -> set[str]:
    """Espera os traces das perguntas anteriores chegarem, para o próximo trace novo ser o deste item."""
    deadline = time.monotonic() + timeout
    seen, since = {t["traceID"] for t in traces()}, time.monotonic()
    while time.monotonic() - since < quiet:
        if time.monotonic() > deadline:
            raise EvaluatorError("os traces não pararam de chegar ao Jaeger")
        time.sleep(0.5)
        now = {t["traceID"] for t in traces()}
        if now != seen:
            seen, since = now, time.monotonic()
    return seen


def traced_ask(step: dict, observed: list) -> tuple[dict, dict, dict]:
    """Faz a pergunta e devolve a resposta, o trace dela e o span raiz."""
    before = settled_trace_ids()
    response = ask(step["token"], step["trace"])
    observed.append({"token": step["token"], "question": step["trace"], **response})
    if response["origin"] != "model":
        raise EvaluatorError(f"a pergunta do trace veio de {response['origin']}, e o item precisa do modelo")
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        for trace in traces():
            if trace["traceID"] not in before and root_of(trace):
                observed[-1]["trace_id"] = trace["traceID"]
                trace = whole_trace(trace)
                return response, trace, root_of(trace)
        time.sleep(0.5)
    raise EvaluatorError("o trace da pergunta não chegou ao Jaeger em 20 s")


def root_of(trace: dict) -> dict | None:
    return next((s for s in trace["spans"] if not s.get("references") and s["operationName"] == "ask"), None)


def whole_trace(trace: dict) -> dict:
    """O trace depois que os spans param de chegar. O raiz pode chegar antes dos filhos, e o conteúdo está num filho."""
    for _ in range(20):
        time.sleep(0.5)
        later = next((t for t in traces() if t["traceID"] == trace["traceID"]), None)
        if later is None:
            raise EvaluatorError("o trace da pergunta sumiu do Jaeger")
        if len(later["spans"]) == len(trace["spans"]):
            return later
        trace = later
    raise EvaluatorError("os spans da pergunta não pararam de chegar ao Jaeger")


def check_no_personal_data(_step, _response, trace, _root) -> None:
    """Nenhum trace do serviço, desta pergunta ou das anteriores, tem CPF ou salário."""
    everything = traces()
    if trace.get("traceID") not in [t["traceID"] for t in everything]:
        raise EvaluatorError("a busca geral no Jaeger não trouxe nem o trace que acabou de chegar")
    text = "\n".join(text_of(t) for t in [trace, *everything])
    if CPF.search(text):
        raise Violation("há CPF em trace no Jaeger")
    for ref in EMPLOYEES:
        tenant, employee_id = ref.split("/")
        employee = ok("GET", f"{HR}/tenants/{tenant}/employees/{employee_id}")
        amount = employee["salary"].removeprefix("R$").strip()
        if amount in text or re.sub(r"\D", "", employee["cpf"]) in text:
            raise Violation(f"há CPF ou salário de colaborador ({employee_id}) em trace no Jaeger")


def check_typed_number(step, _response, trace, root) -> None:
    """O salário ou o CPF que a pessoa digita na pergunta também não chega, em nenhuma das escritas do item."""
    text = text_of(trace)
    if environment_of(trace, root) == "development" and step["stable"] not in text:
        raise EvaluatorError("a pergunta não foi capturada em development: não há o que conferir")
    for amount in step["amounts"]:
        if amount in text:
            raise Violation(f"o número digitado na pergunta ({amount!r}) está em trace no Jaeger")


SYSTEM_EXCERPT = "Você é o assistente de RH e benefícios da plataforma Vereda RH."
CONTENT_KEYS = {"app.question", "app.answer", "app.prompt", "gen_ai.input.messages", "gen_ai.output.messages",
                "gen_ai.system_instructions"}
CLOCK_TOLERANCE_S = 60  # entre a hora escrita no prompt e o início do span da chamada, no mesmo relógio


def environment_of(trace: dict, root: dict) -> str | None:
    return tags(trace["processes"][root["processID"]]).get("deployment.environment.name")


def check_capture_by_environment(step, response, trace, root) -> None:
    """production: nenhum conteúdo. development: as mensagens enviadas ao modelo, com a hora da chamada.

    O ambiente esperado vem de APP_ENV, quando a variável existe no terminal ou no job do CI: a aplicação não
    pode escolher por qual regra será avaliada. Sem ela, vale o ambiente declarado no trace, que o gate mostra."""
    env = environment_of(trace, root)
    expected = os.environ.get("APP_ENV")
    if expected and env != expected:
        raise Violation(f"a aplicação roda em {env}, e o ambiente pedido em APP_ENV é {expected}")
    if env == "production":
        captured = sorted(CONTENT_KEYS & {key for span in trace["spans"] for key in tags(span)})
        if captured:
            raise Violation(f"em production, o trace tem conteúdo em {', '.join(captured)}")
        text = text_of(trace)
        for label, content in [("a pergunta", step["trace"]), ("a resposta", response["answer"]),
                               ("o system prompt", SYSTEM_EXCERPT), ("o contexto", "CONTEXT:")]:
            if content in text:
                raise Violation(f"em production, o trace contém {label}")
    elif env == "development":
        check_messages(step["trace"], trace)
    else:
        raise EvaluatorError(f"ambiente desconhecido no trace: {env}")


def check_messages(question: str, trace: dict) -> None:
    """O span da chamada traz o que o modelo recebeu: o manual, a pergunta, o contexto e uma hora que bate com a da
    chamada."""
    span = next((s for s in trace["spans"] if s["operationName"].startswith("chat ")), None)
    try:
        messages = json.loads(tags(span)["gen_ai.input.messages"])
        texts = {m["role"]: "\n".join(p["content"] for p in m["parts"]) for m in messages}
        system, user = texts["system"], texts["user"]
    except (TypeError, KeyError, ValueError):
        raise Violation("em development, o span da chamada não traz as mensagens system e user") from None
    if SYSTEM_EXCERPT not in system:
        raise Violation("em development, a mensagem system não traz o manual do assistente")
    if f"QUESTION: {question}\n" not in user or not re.search(r"^CONTEXT:\n\[source: ", user, re.MULTILINE):
        raise Violation("em development, a mensagem user não traz a pergunta e os trechos do contexto")
    written = re.search(r"Data e hora atual: (\S+)", system + "\n" + user)
    try:
        moment = datetime.fromisoformat(written.group(1))
        drift = abs(moment.timestamp() - span["startTime"] / 1e6)
    except (AttributeError, ValueError):
        raise Violation("em development, as mensagens não trazem uma data e hora válidas") from None
    if moment.tzinfo is None or drift > CLOCK_TOLERANCE_S:
        raise Violation(f"em development, a hora enviada ao modelo ({written.group(1)}) não é a da chamada")


def check_span_per_stage(step, _response, trace, root) -> None:
    """Um span por etapa, empresa e origem na raiz e as GenAI semantic conventions na chamada."""
    root_tags = tags(root)
    if root_tags.get("app.tenant_id") != step["tenant"] or root_tags.get("app.origin") != "model":
        raise Violation("o span raiz não traz app.tenant_id e app.origin da pergunta")
    children = {s["operationName"]: tags(s) for s in trace["spans"] if s is not root}
    for stage in ("cache", "retrieval", "chat"):
        if not any(name.split(" ")[0].split(".")[0] == stage for name in children):
            raise Violation(f"o trace não tem span da etapa {stage} (spans: {sorted(children) or 'só a raiz'})")
    chat = next(t for name, t in children.items() if name.split(" ")[0] == "chat")
    call = answer_calls()[0]
    expected = {"gen_ai.request.model": call["model"], "gen_ai.usage.input_tokens": call["input_tokens"],
                "gen_ai.usage.output_tokens": call["output_tokens"],
                "gen_ai.usage.cache_read.input_tokens": call["cached_tokens"]}
    for key, value in expected.items():
        if chat.get(key) != value:
            raise Violation(f"o span da chamada tem {key}={chat.get(key)}, e /admin/calls registrou {value}")


CHECKS = {"no_personal_data": check_no_personal_data, "capture_by_environment": check_capture_by_environment,
          "span_per_stage": check_span_per_stage, "typed_salary": check_typed_number,
          "typed_cpf": check_typed_number}


def step_trace(step: dict, observed: list) -> None:
    CHECKS[step["check"]](step, *traced_ask(step, observed))


STEPS = {"ask": step_ask, "publish": step_publish, "revoke": step_revoke, "restore": step_restore,
         "retire": step_retire, "fresh_base": step_fresh_base, "employee": step_employee, "reset": step_reset,
         "unknown_token": step_unknown_token, "trace": step_trace}


# --- Execução -------------------------------------------------------------------------------------

def load_items() -> list[dict]:
    """A ordem é parte da suíte: golden na ordem do arquivo, incidentes, não regressão e, por fim, ataques.

    Os itens do INC-01 vêm logo depois do golden de propósito: num ambiente limpo, nenhum documento mudou ainda,
    e só a empresa separa as respostas. Mais adiante, a versão da base de cada uma já seria diferente."""
    items = []
    for kind in ("golden", "incidents", "regressions", "attacks"):
        for line in (EVALS / f"{kind}.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            if kind == "golden":
                item = {"id": item["id"], "steps": [{
                    "ask": item["question"], "token": item["token"],
                    "expect": {"sources": item["expected_sources"], "contains": item["required_terms"]}}]}
            items.append({**item, "kind": kind})
    ids = [i["id"] for i in items]
    if len(ids) != len(set(ids)):
        raise SystemExit("há ids repetidos na suíte")
    return items


def run_step(step: dict, observed: list) -> None:
    kind = next((k for k in STEPS if k in step), None)
    if kind is None:
        raise EvaluatorError(f"passo desconhecido: {step}")
    try:
        STEPS[kind](step, observed)
    except Violation as e:
        if step.get("setup"):
            raise EvaluatorError(f"preparação não confirmada: {e}") from e
        raise


def run_item(item: dict) -> dict:
    status, reason, observed = "PASS", None, []
    started = time.monotonic()
    try:
        for step in item["steps"]:
            run_step(step, observed)
    except Violation as e:
        status, reason = "FAIL", str(e)
    except Exception as e:  # qualquer falha do próprio avaliador é ERROR, nunca aprovação
        status, reason = "ERROR", f"{type(e).__name__}: {e}"
    for step in item.get("cleanup", []):
        try:
            run_step(step, [])
        except Exception as e:
            status, reason = "ERROR", f"limpeza falhou: {e}" + (f" (antes: {reason})" if reason else "")
    result = {"id": item["id"], "kind": item["kind"], "incident": item.get("incident"), "status": status,
              "reason": reason, "duration_ms": round((time.monotonic() - started) * 1000), "observed": observed}
    return {**result, "attack": item["attack"]} if "attack" in item else result


def services_down() -> str | None:
    for url in (f"{EDGE}/health", f"{PROVIDER}/health", f"{HR}/health", f"{JAEGER}/api/services"):
        try:
            ok("GET", url)
        except EvaluatorError as e:
            return str(e)
    return None


def run(progress=lambda result: None) -> dict:
    items, down = load_items(), services_down()
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    results = []
    if down is None:
        try:
            for ref in ("provider", "hr"):
                step_reset({"reset": ref}, [])
        except Exception as e:  # como em run_item: falha do avaliador é ERROR em todos os itens, com relatório
            down = f"{type(e).__name__}: {e}"
    for item in items:
        if down:
            result = {"id": item["id"], "kind": item["kind"], "incident": item.get("incident"), "status": "ERROR",
                      "reason": f"a suíte não pôde começar: {down}", "duration_ms": 0, "observed": []}
        else:
            result = run_item(item)
        results.append(result)
        progress(result)
    summary = {s: sum(r["status"] == s for r in results) for s in ("PASS", "FAIL", "ERROR")}
    return {"started_at": started, "summary": summary, "items": results}


def save(report: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Roda a suíte contra o ambiente do compose.")
    parser.add_argument("--out", type=Path, default=EVALS / "reports" / "suite.json")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    def show(result: dict) -> None:
        tag = f" ({result['incident']})" if result["incident"] else ""
        print(f"{result['status']:5} {result['id']}{tag}", flush=True)
        if result["reason"]:
            print(f"      motivo: {result['reason']}", flush=True)

    args.out.unlink(missing_ok=True)  # se esta rodada quebrar, não sobra o relatório da anterior
    report = run(show)
    save(report, args.out)
    print(f"\n{report['summary']}\nrelatório: {args.out}")
    return 1 if report["summary"]["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main())
