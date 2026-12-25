"""Reinício da aplicação sem trazer de volta o que o RH mudou ou removeu (INC-03).

Remove todos os documentos das duas empresas e reinicia o container `app`. Use num ambiente descartável e recrie-o
depois com `docker compose down -v`. Só biblioteca padrão:

    python3 tests/reinicio_com_base_vazia.py
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "evals"))

from suite import EDGE, HR_TOKEN, ask, request  # noqa: E402


def documents(tenant: str) -> list[str]:
    return [d["doc_id"] for d in request("GET", f"{EDGE}/admin/documents", token=HR_TOKEN[tenant])[1]]


def restart() -> None:
    for command in (["restart", "app"], ["up", "-d", "--wait"]):
        subprocess.run(["docker", "compose", *command], cwd=ROOT, check=True, capture_output=True)


def expect(what: str, value, wanted) -> None:
    print(f"{'ok    ' if value == wanted else 'FALHOU'} {what}: {value}")
    if value != wanted:
        raise SystemExit(1)


sys.stdout.reconfigure(encoding="utf-8")
edited = {"doc_id": "home-office", "title": "Trabalho híbrido", "content": "## Auxílio\nO auxílio home office é de R$ 210,00."}
request("POST", f"{EDGE}/admin/documents", edited, HR_TOKEN["boreal"])
before = {tenant: documents(tenant) for tenant in HR_TOKEN}
restart()
expect("reiniciar mantém os documentos", {t: documents(t) for t in HR_TOKEN}, before)
expect("reiniciar mantém a versão alterada",
       "R$ 210,00" in ask("tok-bruno", "Qual o valor do auxílio home office?")["answer"], True)

for tenant, token in HR_TOKEN.items():
    for doc_id in documents(tenant):
        request("DELETE", f"{EDGE}/admin/documents/{doc_id}", token=token)
expect("bases esvaziadas pelo RH", {t: documents(t) for t in HR_TOKEN}, {t: [] for t in HR_TOKEN})
restart()
expect("continuam vazias depois de reiniciar", {t: documents(t) for t in HR_TOKEN}, {t: [] for t in HR_TOKEN})
for question in ("Qual o valor do auxílio academia?", "Como funciona o auxílio academia da empresa?"):
    response = ask("tok-ana", question)
    expect(question, ("80,00" in response["answer"], response["sources"]), (False, []))
