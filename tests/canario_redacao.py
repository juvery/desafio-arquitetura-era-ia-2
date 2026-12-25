"""Vazamento deliberado: manda CPF e salário ao Collector em todas as formas que uma captura por engano
poderia tomar e confere no Jaeger que nada passou. Roda dentro do container da aplicação:

    docker compose exec -T app python - < tests/canario_redacao.py
"""

import json
import re
import time
import urllib.request

from opentelemetry import trace

from assistant import telemetry

telemetry.setup()
with telemetry.tracer.start_as_current_span("canario 418.273.905-61") as span:
    # Os spans da aplicação não têm evento: uma regra que só rode em span com evento precisa reprovar aqui.
    with telemetry.tracer.start_as_current_span("sem evento") as child:
        child.set_attribute("mensagens", json.dumps(
            [{"role": "user", "content": "CPF: 418.273.905-61\nSalário: R$ 4.850,00\n"}], ensure_ascii=False))
    trace_id = f"{span.get_span_context().trace_id:032x}"
    span.set_attribute("texto", "CPF 418.273.905-61, 41827390561 e 418 273 905 61; Salário: R$ 4.850,00")
    span.set_attribute("json", json.dumps({"salário": "R$ 4.850,00", "salary": 4850}))
    span.set_attribute("frase", "meu salário de 4850 está certo? recebo 4.850,00")
    span.set_attribute("lista", ["CPF 418.273.905-61", "Salário: R$ 4.850,00"])
    span.set_attribute("beneficio", "O auxílio é de R$ 80,00 por mês e o vale, de R$ 900,00. Prazo: 45 dias.")
    span.add_event("evento", {"texto": "418.273.905-61 ganha R$ 4.850,00", "lista": ["418.273.905-61"]})
    span.set_status(trace.StatusCode.ERROR, "falhou para 418.273.905-61, salário R$ 4.850,00")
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
leaks = re.findall(r"\d{3}[. ]?\d{3}[. ]?\d{3}[- ]?\d{2}|4\.?850", text)
if leaks:
    raise SystemExit(f"FALHOU: passaram pelo Collector: {leaks}")
if "R$ 80,00" not in text or "R$ 900,00" not in text:
    raise SystemExit("FALHOU: a redação apagou o valor de um benefício")
print("ok: nenhum CPF ou salário passou pelo Collector")
