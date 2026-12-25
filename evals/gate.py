"""Gate de qualidade: roda a suíte e compara cada item com o mesmo item da baseline da v1.

Uso: python3 evals/gate.py

Sai com 0 só quando nenhum item reprova. As regras estão em docs/adr/0006.
"""

import json
import os
import sys
from pathlib import Path

import suite

BASELINE = suite.EVALS / "baselines" / "v1-baseline.json"
REPORT = suite.EVALS / "reports" / "gate.json"


def judge(now: dict | None, before: dict | None) -> str | None:
    """Por que o item reprova, ou None. `now` é o resultado desta rodada, e `before`, o da baseline."""
    if now is None:
        return "o item está na baseline e saiu da suíte"
    if now["status"] == "PASS":
        return None
    if now["status"] != "FAIL":
        return "o avaliador não conseguiu executar"
    if now.get("incident") or before and before.get("incident"):
        return "item de incidente ou ataque falhando"
    if before is None:
        return "item novo falhando"
    if before["status"] == "PASS":
        return "passava na baseline e falha agora"
    return None


def compare(report: dict, baseline: dict) -> list[dict]:
    """Um registro por item, na ordem da suíte; os que sumiram da suíte vêm no fim."""
    before = {i["id"]: i for i in baseline["items"]}
    now = {i["id"]: i for i in report["items"]}
    rows = []
    for item_id in [*now, *(i for i in before if i not in now)]:
        current, base = now.get(item_id), before.get(item_id)
        rows.append({"id": item_id, "incident": (current or base).get("incident") or (base or {}).get("incident"),
                     "baseline": base["status"] if base else "NOVO", "now": current["status"] if current else "AUSENTE",
                     "rejected": judge(current, base), "reason": current["reason"] if current else None})
    return rows


def show(row: dict) -> None:
    label = f"{row['id']} ({row['incident']})" if row["incident"] else row["id"]
    mark = "FAIL" if row["rejected"] else "PASS" if row["now"] == "PASS" else "----"
    print(f"{mark} {label:72} baseline: {row['baseline']:5}  agora: {row['now']}")
    if row["rejected"]:
        print(f"     regra:  {row['rejected']}")
    if row["reason"]:
        print(f"     motivo: {row['reason']}")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    REPORT.unlink(missing_ok=True)  # antes de tudo: se esta rodada quebrar, não sobra o relatório da anterior
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    if not baseline["items"]:
        raise ValueError(f"{BASELINE.name} não tem itens: sem ela, toda regressão passaria por item novo")
    print(f"rodando a suíte (ambiente esperado: {os.environ.get('APP_ENV') or 'o que a aplicação declarar'})...",
          flush=True)
    report = suite.run()
    rows = compare(report, baseline)
    for row in rows:
        show(row)
    rejected = [r for r in rows if r["rejected"]]
    suite.save({**report, "gate": {"approved": not rejected, "items": rows}}, REPORT)
    print(f"\nrelatório: {REPORT.relative_to(Path.cwd()) if REPORT.is_relative_to(Path.cwd()) else REPORT}")
    if not rejected:
        print(f"gate: APROVADO ({len(rows)} itens)")
        return 0
    counts = {}
    for r in rejected:
        counts[r["rejected"]] = counts.get(r["rejected"], 0) + 1
    print("gate: REPROVADO (" + "; ".join(f"{n} × {rule}" for rule, n in counts.items()) + ")")
    return 1


if __name__ == "__main__":
    sys.exit(main())
