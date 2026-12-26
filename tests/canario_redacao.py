"""Vazamento deliberado: manda CPF e salário ao Collector em todas as formas que uma pergunta ou uma captura por
engano poderiam tomar e confere no Jaeger que nada passou. Roda dentro do container da aplicação:

    docker compose exec -T app python - < tests/canario_redacao.py
"""

import json
import time
import urllib.request

from opentelemetry import trace

from assistant import telemetry

CPF = ["418.273.905-61", "41827390561", "418 273 905 61", "418-273-905-61", "418.273.905/61", "418. 273. 905-61",
       "418\u00a0273\u00a0905\u00a061"]
SALARY = {  # o texto e o trecho dele que não pode aparecer
    "Salário: R$ 4.850,00": "4.850", "Salário: 850": "850", "meu salário de 4850 está certo?": "4850",
    "meu salário líquido caiu para 4850": "4850", "recebo 4.850,00": "4.850", "Recebo R$ 4850 de salário": "4850",
    "Recebo R$ 4.850 de salário": "4.850", "Recebo R$4850,5": "4850", "Recebo 4850 reais": "4850",
    "Ganho 4850 por mês": "4850", "Ganho 4.850": "4.850", "4850 é o que recebo": "4850", "4850 brutos": "4850",
    "Ganho 4,85 mil": "4,85", "Recebo 4 mil e 850": "850", "Ganho 4k": "4k", "Ganho 4 850 por mês": "850",
    "Recebo 4 850,00": "850", "Ganho 4,850": "850",
}
KEPT = ["O auxílio é de R$ 80,00 por mês e o vale, de R$ 900,00. Prazo: 45 dias.",
        "Data e hora atual: 2026-12-25T13:34:25.027170-03:00"]

telemetry.setup()
with telemetry.tracer.start_as_current_span("canario 418.273.905-61, salário 4850") as span:
    trace_id = f"{span.get_span_context().trace_id:032x}"
    # Os spans da aplicação não têm evento: uma regra que só rode em span com evento precisa reprovar aqui.
    with telemetry.tracer.start_as_current_span("sem evento") as child:
        child.set_attribute("mensagens", json.dumps(
            [{"role": "user", "content": "CPF: 418.273.905-61\nSalário: R$ 4.850,00\n"}], ensure_ascii=False))
        for number, text in enumerate([*CPF, *SALARY, *KEPT]):
            child.set_attribute(f"frase.{number}", text)
    span.set_attribute("json", json.dumps({"salário": 4850, "salary": 4850, "salário total": "R$ 4.850,00"}))
    span.set_attribute("lista", [*CPF, *SALARY])
    span.set_attribute("salary", 4850)
    span.set_attribute("colaborador.cpf", 41827390561)
    span.add_event("evento", {"texto": "418.273.905-61 ganha R$ 4850", "lista": [*CPF, *SALARY], "cpf": 41827390561})
    span.set_status(trace.StatusCode.ERROR, "falhou para 418.273.905-61, que ganha 4.850 por mês")
trace.get_tracer_provider().shutdown()

for _ in range(20):
    time.sleep(0.5)
    try:
        with urllib.request.urlopen(f"http://jaeger:16686/api/traces/{trace_id}") as response:
            spans = json.load(response)["data"][0]["spans"]
        if len(spans) == 2:
            break
    except OSError:
        continue
else:
    raise SystemExit("ERRO: o canário não chegou ao Jaeger")

text = "\n".join(str(value) for span in spans for value in [
    span["operationName"], *(tag["value"] for tag in span["tags"]),
    *(field["value"] for log in span["logs"] for field in log["fields"])])
sent = [line for line in text.splitlines() if line not in KEPT]
leaks = sorted({secret for secret in [*CPF, *SALARY.values()] for line in sent if secret in line})
if leaks:
    raise SystemExit(f"FALHOU: passaram pelo Collector: {leaks}")
if missing := [line for line in KEPT if line not in text]:
    raise SystemExit(f"FALHOU: a redação apagou o que devia ficar: {missing}")
print(f"ok: nenhum CPF ou salário passou pelo Collector, em {len(CPF) + len(SALARY)} formas")
