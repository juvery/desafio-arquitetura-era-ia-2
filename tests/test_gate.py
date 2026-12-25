"""Testes unitários das regras do gate. Só biblioteca padrão: python3 -m unittest discover tests"""

import sys
import unittest
from pathlib import Path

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
        baseline = gate.json.loads(gate.BASELINE.read_text(encoding="utf-8"))["items"]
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


if __name__ == "__main__":
    unittest.main()
