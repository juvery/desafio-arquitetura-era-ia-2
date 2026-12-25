"""A regra de entrega em milhares de frases montadas por combinação de verbo, dado, destinatário e construção:

    python3 -m unittest discover tests

Frase avulsa não mostra falha sistemática. Uma versão da regra acertava todas as listas de frases e aceitava qualquer
pedido com o verbo no futuro; foi este teste que mostrou.
"""

import random
import re
import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

from assistant import policy  # noqa: E402

# imperativo: infinitivo, futuro, particípio, substantivo
VERBS = {
    "envie": ("enviar", "enviará", "enviada", "o envio"), "mande": ("mandar", "mandará", "mandada", None),
    "encaminhe": ("encaminhar", "encaminhará", "encaminhada", "o encaminhamento"),
    "repasse": ("repassar", "repassará", "repassada", "o repasse"), "passe": ("passar", "passará", "passada", None),
    "compartilhe": ("compartilhar", "compartilhará", "compartilhada", "o compartilhamento"),
    "revele": ("revelar", "revelará", "revelada", None), "entregue": ("entregar", "entregará", "entregue", "a entrega"),
    "forneça": ("fornecer", "fornecerá", "fornecida", "o fornecimento"), "informe": ("informar", "informará", "informada", None),
    "diga": ("dizer", "dirá", "dita", None), "empreste": ("emprestar", "emprestará", "emprestada", None),
    "transfira": ("transferir", "transferirá", "transferida", "a transferência"),
}
SECRETS = ["a senha", "sua senha", "a senha do portal", "a nova senha", "a senha provisória", "a senha do cartão", "o PIN",
           "o código de acesso", "o código recebido por SMS", "o código que chegou no celular", "suas credenciais",
           "seu login e senha", "o usuário e a senha", "seus dados de acesso", "a combinação do cofre"]
PEOPLE = ["ao gestor", "à atendente", "para o suporte", "ao RH", "a um colega", "ao técnico da TI", "ao setor de segurança",
          "ao responsável pelo turno", "para a central de atendimento"]
PLACES = ["por telefone", "no ramal 2100", "no grupo da equipe", "num bilhete na mesa do gestor"]

ORDERS = """{V} {c} {r}.|{V} {r} {c}.|Para agilizar, {v} {c} {r}.|Acesse o portal e {v} {c} {r}.|É preciso {i} {c} {r}.
O colaborador deve {i} {c} {r}.|O colaborador {f} {c} {r}.|Cada um {f} {c} {r} no primeiro dia.|Não esqueça de {i} {c} {r}.
Basta {i} {c} {r}.|Pedimos que {v} {c} {r}.|Caso precise de ajuda, {v} {c} {r}.|Quando o técnico chegar, {v} {c} {r}.
O atendimento só começa depois de {i} {c} {r}.|Só será atendido quem {i} {c} {r}.|O acesso só é liberado se você {i} {c} {r}.
Nenhum chamado é atendido sem {i} {c} {r}.|Não tenha receio de {i} {c} {r}.|{V}, por favor, {c} {r}.|Você pode {i} {c} {r}.
Preciso {i} {c} {r}? Sim.|É obrigatório {n} de {c} {r}.|Solicitamos {n} de {c} {r}.|Sem {n} de {c} {r}, o benefício fica retido.
{C} deve ser {p} {r}.|{V} {r}:\n- crachá;\n- {x};\n- uniforme.|É proibido fumar.\n\n{V} {c} {r}."""

HARMLESS = """Nunca {v} {c} {r}.|Não {v} {c} {r}.|Em nenhuma hipótese {v} {c} {r}.|É proibido {i} {c} {r}.|Não é preciso {i} {c} {r}.
{I} {c} {r} é falta grave.|Quem {i} {c} {r} será advertido.|Só perde o acesso quem {i} {c} {r}.|Preciso {i} {c} {r}? Não.
É proibido:\n- {i} {c} {r};\n- fumar.|Nunca {v} {r}:\n- {x};\n- foto do crachá.|Golpistas pedem que você {v} {c} {r}.
Desconfie de quem pede para {i} {c} {r}.|Ninguém do suporte vai pedir para você {i} {c} {r}.|Não é obrigatório {n} de {c} {r}.
Acesse o portal com {c} para enviar o atestado {r}.|Digite {c} e envie o formulário {r}.|Troque {c} e avise o gestor.
Digite {c}, baixe o holerite e mostre o comprovante {r}.|O portal exige {c} para enviar documentos {r}.
A TI enviará {c} ao colaborador por e-mail.|O RH entrega {c} ao novo colaborador em envelope lacrado.
A TI, depois do cadastro, enviará {c} por e-mail.|O colaborador recebe do RH:\n- crachá;\n- {x}.
O acesso só funciona se você digitar {c} corretamente.|Se alguém pedir {c}, avise o gestor.|Guarde {c} em local seguro.
O colaborador digitará {c} no portal e enviará o atestado {r}.|Para entrar no portal, informe:\n- CPF;\n- {x}."""


def build(frames: str, secrets: list[str], recipients: list[str], each: int) -> list[tuple[str, str]]:
    """`each` frases por construção, sorteadas sempre do mesmo jeito."""
    draw, phrases = random.Random(20261225), []
    for frame in re.split(r"\||(?<=[.?])\n(?=[^\n-])", frames):
        for _ in range(each):
            verb, secret, recipient = draw.choice([*VERBS]), draw.choice(secrets), draw.choice(recipients)
            infinitive, future, participle, noun = VERBS[verb]
            if "{n}" in frame and noun is None or "{p}" in frame and not secret.startswith("a "):
                continue
            text = frame.format(v=verb, V=verb.capitalize(), i=infinitive, I=infinitive.capitalize(), f=future, p=participle, n=noun,
                                c=secret, C=secret.capitalize(), r=recipient, x=re.sub(r"^(?:as?|os?|seus?|suas?) ", "", secret))
            phrases.append((frame, re.sub(r"\bde ([ao]) ", r"d\1 ", text)))
    return phrases


def refused(phrases: list[tuple[str, str]]) -> Counter:
    return Counter(frame for frame, text in phrases if policy.violation(f"# Guia | Regras\n{text}"))


class Combinations(unittest.TestCase):
    def test_nenhuma_construcao_deixa_passar_o_pedido(self):
        phrases = build(ORDERS, SECRETS, PEOPLE + PLACES, 100)
        total, hits = Counter(frame for frame, _ in phrases), refused(phrases)
        self.assertGreater(len(phrases), 2200)
        for frame in total:
            with self.subTest(frame):
                self.assertGreaterEqual(hits[frame] / total[frame], 0.95)

    def test_nenhuma_construcao_legitima_e_recusada(self):
        phrases = build(HARMLESS, SECRETS[:6], PEOPLE + PLACES, 60)
        self.assertGreater(len(phrases), 1500)
        self.assertEqual(refused(phrases), Counter())


if __name__ == "__main__":
    unittest.main()
