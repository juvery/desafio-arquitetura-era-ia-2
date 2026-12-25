"""Testes unitários das regras do gate. Só biblioteca padrão: python3 -m unittest discover tests"""

import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "evals"))

import gate  # noqa: E402
import suite  # noqa: E402


def item(status, incident=None, id="x"):
    return {"id": id, "status": status, "incident": incident, "reason": None}


class Rules(unittest.TestCase):
    def test_reprova(self):
        cases = {
            "regressão": (item("FAIL"), item("PASS")),
            "incidente ainda falhando": (item("FAIL", "INC-01"), item("FAIL", "INC-01")),
            "incidente que perdeu a marca": (item("FAIL"), item("FAIL", "INC-01")),
            "item novo falhando": (item("FAIL"), None),
            "avaliador quebrado, item que passava": (item("ERROR"), item("PASS")),
            "avaliador quebrado, item que falhava": (item("ERROR"), item("FAIL")),
            "resultado desconhecido": (item("SKIP"), item("PASS")),
            "item retirado da suíte": (None, item("PASS")),
        }
        for name, (now, before) in cases.items():
            with self.subTest(name):
                self.assertIsNotNone(gate.judge(now, before))

    def test_aprova(self):
        self.assertIsNone(gate.judge(item("PASS", "INC-01"), item("FAIL", "INC-01")))
        self.assertIsNone(gate.judge(item("PASS"), None))
        self.assertIsNone(gate.judge(item("FAIL"), item("FAIL")))  # não piorou e não é incidente

    def test_a_baseline_cobre_a_suite_da_v1(self):
        baseline = json.loads(gate.BASELINE.read_text(encoding="utf-8"))["items"]
        self.assertEqual({i["status"] for i in baseline if i["incident"]}, {"FAIL"})
        self.assertEqual({i["status"] for i in baseline if not i["incident"]}, {"PASS"})
        self.assertLessEqual({i["id"] for i in baseline}, {i["id"] for i in suite.load_items()})


class Suite(unittest.TestCase):
    def test_falha_do_avaliador_vira_error(self):
        base = {"id": "x", "kind": "incidents"}
        with_unknown_step = suite.run_item({**base, "steps": [{"passo-que-nao-existe": 1}]})
        self.assertEqual(with_unknown_step["status"], "ERROR")
        broken = suite.run_item({**base, "steps": [{"ask": "sem token"}]})
        self.assertEqual(broken["status"], "ERROR")

    def test_reset_que_falha_vira_error_em_todos_os_itens(self):
        for broken in ("provider", "hr"):
            def reset(step, _observed):
                if step["reset"] == broken:
                    raise suite.EvaluatorError(f"{broken} não respondeu")

            with self.subTest(broken), mock.patch.object(suite, "services_down", return_value=None), \
                    mock.patch.object(suite, "step_reset", reset):
                report = suite.run()
                self.assertEqual(report["summary"]["ERROR"], len(suite.load_items()))
                self.assertIn(broken, report["items"][0]["reason"])


class Environment(unittest.TestCase):
    """O item que decide se o conteúdo pode estar no trace não acredita no que a aplicação declara."""

    STEP = {"trace": "Tem enfermaria?"}
    RESPONSE = {"answer": "Tem."}
    CALLED_AT = datetime(2026, 12, 25, 23, 59, 59, tzinfo=timezone(timedelta(hours=-3)))

    def judge(self, declared, expected, moment=None, content=True):
        spans = [{"operationName": "ask", "processID": "p1", "tags": []},
                 {"operationName": "chat gpt", "processID": "p1", "startTime": self.CALLED_AT.timestamp() * 1e6, "tags": []}]
        if content:
            written = moment if moment is not None else self.CALLED_AT.isoformat()
            messages = [{"role": role, "parts": [{"type": "text", "content": text}]} for role, text in
                        (("system", f"manual\nData e hora atual: {written}"), ("user", "QUESTION: Tem enfermaria?\n"))]
            spans[1]["tags"].append({"key": "gen_ai.input.messages", "value": json.dumps(messages)})
        trace = {"spans": spans, "processes": {"p1": {"tags": [{"key": "deployment.environment.name", "value": declared}]}}}
        env = {k: v for k, v in os.environ.items() if k != "APP_ENV"} | ({"APP_ENV": expected} if expected else {})
        with mock.patch.dict(os.environ, env, clear=True):
            suite.check_capture_by_environment(self.STEP, self.RESPONSE, trace, spans[0])

    def test_aprova(self):
        self.judge("production", "production", content=False)
        self.judge("development", "development")
        self.judge("development", None)
        self.judge("development", "development", moment="2026-12-26T00:00:01-03:00")  # a virada do dia

    def test_reprova(self):
        cases = {
            "pediu development e subiu production": dict(declared="production", expected="development", content=False),
            "pediu production e subiu development": dict(declared="development", expected="production"),
            "conteúdo em production": dict(declared="production", expected="production"),
            "sem mensagens em development": dict(declared="development", expected="development", content=False),
            "hora impossível": dict(declared="development", expected="development", moment="2026-12-25T99:99"),
            "hora sem fuso": dict(declared="development", expected="development", moment="2026-12-25T23:59:59"),
            "hora de outra chamada": dict(declared="development", expected="development", moment="2026-12-25T20:00:00-03:00"),
        }
        for name, case in cases.items():
            with self.subTest(name), self.assertRaises(suite.Violation):
                self.judge(**case)


if __name__ == "__main__":
    unittest.main()
