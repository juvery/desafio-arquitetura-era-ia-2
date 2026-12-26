"""As regras de redação de otel/collector.yaml, lidas do arquivo e aplicadas aqui em frases com salário e CPF:

    python3 -m unittest discover tests

É uma emulação, para cobrir muitas frases em pouco tempo. Quem prova que o Collector as aplica em span, evento e
status, e que o Jaeger não recebe o dado, é tests/canario_redacao.py, com a stack no ar.
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATEMENT = re.compile(r'replace_all_patterns\((\w+)\.attributes, "value", "((?:[^"\\]|\\.)*)", "((?:[^"\\]|\\.)*)"\)')


def load_rules() -> dict[str, list[tuple[str, str]]]:
    """As regras de cada contexto, com os escapes do OTTL e do Collector desfeitos."""
    rules: dict[str, list[tuple[str, str]]] = {}
    for context, *rule in STATEMENT.findall((ROOT / "otel" / "collector.yaml").read_text(encoding="utf-8")):
        rules.setdefault(context, []).append(tuple(text.replace("\\\\", "\\").replace("$$", "$") for text in rule))
    return rules


def redact(text: str) -> str:
    for pattern, replacement in load_rules()["span"]:
        in_python = pattern.replace(r"\z", r"\Z").replace(r"\pZ", "[ \u00a0\u202f]")  # as duas diferenças para o RE2
        text = re.sub(in_python, lambda m: re.sub(r"\$\{(\d)\}", lambda g: m[int(g[1])] or "", replacement), text)
    return text


class Redaction(unittest.TestCase):
    def test_as_regras_sao_as_mesmas_em_span_evento_e_recurso(self):
        rules = load_rules()
        self.assertEqual(set(rules), {"span", "spanevent", "resource"})
        self.assertEqual(len(rules["span"]), 4)
        self.assertTrue(rules["span"] == rules["spanevent"] == rules["resource"])

    def test_cpf_digitado(self):
        """Com espaço depois do ponto, em volta do traço ou inseparável, como em texto colado."""
        for cpf in ("418.273.905-61", "41827390561", "418 273 905 61", "418.273.905/61", "418. 273. 905-61", "418.273.905 - 61",
                    "418\u00a0273\u00a0905\u00a061"):
            with self.subTest(cpf):
                self.assertEqual(redact(f"o CPF {cpf} é meu"), "o CPF [CPF REDIGIDO] é meu")

    def test_salario_digitado_em_frase_comum(self):
        phrases = json.loads((ROOT / "tests" / "salarios.json").read_text(encoding="utf-8"))
        legible = {text for text, amount in phrases.items() if amount in redact(text)}
        self.assertEqual(len(phrases), 165)
        self.assertEqual(legible, {  # o número está longe de qualquer palavra de dinheiro
            "O desconto de 6% sobre 3100 é do VT?", "o meu é 2 mil e 300 reais? não, é 2300, confere o ponto pra mim"})

    def test_o_que_nao_e_salario_continua_legivel(self):
        for text in ("Data e hora atual: 2026-12-25T13:34:25.027170-03:00", "O auxílio é de R$ 80,00 por mês, com o salário.",
                     "R$ 900,00 por mês, creditado no cartão", "com custo de R$ 180,00 por dependente ao mês",
                     "Saldo de férias disponível: 18 dias.", "filhos de até 24 anos", "férias em janeiro de 2027",
                     "das 11h às 14h", "ligue 0800 123 4567", "30 dias de férias a cada 12 meses", "bloco 7 e 10 km"):
            with self.subTest(text):
                self.assertEqual(redact(text), text)

    def test_formas_que_ainda_passam(self):
        """Limites declarados no ADR 0005. Se um deles deixar de passar, o ADR precisa mudar junto."""
        for text in ("Ganho seis mil por mês", "Minha renda é 950", "3980 na conta todo dia 5", "Caiu 6237 na conta",
                     "Meu 13º foi 6264", "6256 de remuneração", "6266 R$ por mês"):
            with self.subTest(text):
                self.assertEqual(redact(text), text)
        self.assertEqual(redact("Ganho entre 6262 e 7262"), "Ganho entre [VALOR REDIGIDO] e 7262")


if __name__ == "__main__":
    unittest.main()
