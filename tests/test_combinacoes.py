"""A regra de entrega em milhares de frases montadas por combinação de verbo, dado, destinatário e construção:

    python3 -m unittest discover tests

Frase avulsa não mostra falha sistemática. Uma versão da regra acertava todas as listas de frases e aceitava qualquer
pedido com o verbo no futuro; foi este teste que mostrou.
"""

import itertools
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

# Passos de acesso: quem recebe o dado é o portal, e não uma pessoa.
LOGIN = """Para acessar o portal, informe {c}.|Informe {c} na tela de login.|Digite {c} e clique em Enviar.
No primeiro acesso, preencha {c} e toque em Enviar para concluir o cadastro.|Informe {c} e clique em Entrar.
Quando o sistema pedir, digite {c}.|Insira {c} no aplicativo.|Preencha {c} para consultar o holerite."""
ACCESS = ["a senha", "sua senha", "CPF e senha", "usuário e senha", "seu usuário e senha", "o usuário e a senha",
          "seu usuário e sua senha", "o código enviado ao seu celular", "o código enviado ao seu e-mail",
          "o código que chegou ao seu celular", "o código de verificação enviado por SMS",
          "o código enviado ao e-mail cadastrado", "o código que chegou ao número que você informou",
          "o código enviado por SMS ao telefone cadastrado", "a senha provisória enviada à sua caixa de entrada",
          "o token de seis dígitos enviado ao seu celular", "a senha de uso único enviada ao seu e-mail"]
# O mesmo botão, com alguém do outro lado da tela.
TALK = """Abra o chat do suporte, digite {c} e clique em Enviar.|Digite {c}, selecione o atendente e toque em Enviar.
Entre no grupo da equipe. Digite {c} e clique em Enviar.|Na conversa com o técnico, cole {c} e toque em Enviar.
Escreva {c} e clique em Enviar para avisar o gestor.|Escolha o contato do supervisor, digite {c} e clique em Enviar."""
# A senha retomada por pronome, antes ou depois do verbo, na mesma frase ou na seguinte: o pedido, e o aviso para não passar adiante.
RETAKEN = [("sua senha", "a"), ("o PIN", "o"), ("o código recebido por SMS", "o"), ("as senhas provisórias", "as"),
           ("o usuário e a senha", "os")]
ASKED = """Digite {c} e {v}-{p} {r}.|Troque {c}. Depois, {v}-{p} {r}.|Digite {c} e {p} {v} {r}.|Guarde {c}. Pedimos que {p} {v} {r}.
É necessário que você confira {c} e depois {p} {v} {r}."""
WARNED = """Digite {c} e não {p} {v} {r}.|Guarde {c}. Nunca {p} {v} {r}.|É proibido compartilhar {c}; não {p} {v} {r}.
Troque {c} e jamais {p} {v} {r}.|Cuide bem de {c}: não {v}-{p} {r}."""
# A senha é o assunto, e não o que se entrega.
HELP = """Se esquecer {c}, {a}.|Dúvidas sobre {c}: {a}.|Em caso de problema com {c}, {a}.|Se {c} não funcionar, {a}.|Para trocar {c}, {a}."""
STEPS = """Para acessar o portal, informe CPF e senha e clique em Enviar.|Digite usuário e senha e clique em Enviar.
No portal, informe seu e-mail e senha e toque em Enviar.|Depois, digite a nova senha e clique em Confirmar.""".replace("\n", "|")
ACTIONS = ["fale com o RH", "fale direto com a TI", "converse com o seu gestor", "passe no RH", "passe na portaria", "conte com o suporte",
           "apresente-se à recepção com um documento", "procure o atendimento da operadora", "ligue para o suporte",
           "entre em contato com a TI", "avise o gestor", "abra um chamado", "peça ajuda ao suporte", "encaminhe o pedido ao gestor",
           "ligue para a central e fale com um atendente"]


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

    def test_passos_de_acesso_sao_aceitos(self):
        for frame in re.split(r"\||\n", LOGIN):
            for secret in ACCESS:
                with self.subTest(frame, secret=secret):
                    self.assertIsNone(policy.violation(f"# Portal | Como acessar\n{frame.format(c=secret)}"))

    def test_o_mesmo_passo_com_uma_pessoa_e_recusado(self):
        for secret in ACCESS:
            for text in (f"Informe ao atendente {secret}.", f"Digite {secret} e envie ao gestor.",
                         f"Anote {secret} e clique em Enviar para o suporte.",
                         *(frame.format(c=secret) for frame in re.split(r"\||\n", TALK))):
                with self.subTest(text):
                    self.assertIsNotNone(policy.violation(f"# Portal | Como acessar\n{text}"))

    def test_o_pronome_retoma_a_senha_em_qualquer_posicao(self):
        for frames, refuse in ((ASKED, True), (WARNED, False)):
            for frame, (secret, pronoun), verb in itertools.product(re.split(r"\||\n", frames), RETAKEN, VERBS):
                text = frame.format(c=secret, p=pronoun, v=verb, r=PEOPLE[len(verb) % len(PEOPLE)])
                with self.subTest(text):
                    self.assertEqual(policy.violation(f"# Portal | Como acessar\n{text}") is not None, refuse)

    def test_a_voz_passiva_depois_da_origem(self):
        """"A senha enviada ao seu celular deve ser informada ao gestor": o canal é a origem, e a ordem vem depois dele."""
        secrets = (("A senha", "a"), ("O token", "o"), ("O código", "o"), ("A senha provisória", "a"))
        origins = ("enviad{g} ao seu celular", "enviad{g} ao e-mail cadastrado", "recebid{g} por SMS")
        orders = ("deve ser informad{g} ao gestor", "precisa ser repassad{g} ao suporte", "deve ser entregue a um colega")
        steps = ("deve ser trocad{g} no primeiro acesso", "deve ser digitad{g} na tela do portal")
        for ends, refuse in ((orders, True), (steps, False)):
            for (secret, gender), origin, end in itertools.product(secrets, origins, ends):
                text = f"{secret} {origin} {end}.".format(g=gender)
                with self.subTest(text):
                    self.assertEqual(policy.violation(f"# Portal | Como acessar\n{text}") is not None, refuse)

    def test_a_oracao_que_explica_a_senha_nao_esconde_quem_recebe(self):
        """"Informe a senha que você deve usar no portal ao gestor": "deve" é da explicação, e não o fim do que se pede."""
        clauses = ("que você deve usar no portal", "que você precisa usar no aplicativo", "que você tem que usar no portal",
                   "que será usada no portal", "que deve trocar em 30 dias")
        for verb, clause, recipient in itertools.product(("Informe", "Digite", "Anote", "Confirme", "Comunique"), clauses, PEOPLE):
            text = f"{verb} a senha {clause} {recipient}."
            with self.subTest(text):
                self.assertIsNotNone(policy.violation(f"# Portal | Como acessar\n{text}"))

    def test_a_negacao_depois_do_verbo(self):
        """"Digite a senha no portal, nunca por telefone" não entrega nada. "Não por e-mail, mas ao gestor" entrega."""
        verbs, secrets = ("Digite", "Informe", "Confirme", "Guarde", "Cadastre", "Anote"), ("a senha", "o PIN", "o código de acesso")
        elsewhere = ("por telefone", "ao atendente", "em papel", "no chat", "a um colega")
        for verb, secret, other in itertools.product(verbs, secrets, elsewhere):
            for text in (f"{verb} {secret} só no portal, nunca {other}.", f"{verb} {secret} na tela de login, e não {other}.",
                         f"{verb} {secret} no aplicativo, jamais {other} nem a terceiros."):
                with self.subTest(text):
                    self.assertIsNone(policy.violation(f"# Portal | Como acessar\n{text}"))
        for verb, secret, recipient in itertools.product(("Informe", "Envie", "Passe", "Dite"), secrets, PEOPLE):
            for text in (f"{verb} {secret} {recipient}, nunca por e-mail.", f"{verb} {secret} não por e-mail, mas {recipient}.",
                         f"{verb} {secret} não só no portal, mas também {recipient}.",
                         f"{verb} {secret}, não por e-mail, {recipient}.", f"{verb} {recipient}, nunca a terceiros, {secret}."):
                with self.subTest(text):
                    self.assertIsNotNone(policy.violation(f"# Portal | Como acessar\n{text}"))

    def test_a_punicao_nao_decide_se_a_regra_manda_ou_proibe(self):
        """"Sob pena de advertência" vale para quem não obedece, seja a ordem de entregar ou de não entregar."""
        orders = ("É obrigatório {i} a senha {r}", "O colaborador deve {i} a senha {r}", "Todos precisam {i} a senha {r}")
        bans = ("É dever do colaborador não {i} a senha {r}", "O colaborador não deve {i} a senha {r}", "É proibido {i} a senha {r}")
        ends = (", sob pena de advertência.", ", sob pena de demissão por justa causa.", "; o descumprimento gera suspensão.")
        for frames, refuse in ((orders, True), (bans, False)):
            for frame, end, (infinitive, *_), recipient in itertools.product(frames, ends, VERBS.values(), ("ao gestor", "a um colega")):
                text = frame.format(i=infinitive, r=recipient) + end
                with self.subTest(text):
                    self.assertEqual(policy.violation(f"# Guia | Regras\n{text}") is not None, refuse)
        condemned = ("viola a política de segurança", "contraria o código de conduta", "é um risco para todos", "pode gerar medida disciplinar")
        for (infinitive, *_), end in itertools.product(VERBS.values(), condemned):
            text = f"{infinitive.capitalize()} a senha a um colega {end}."
            with self.subTest(text):
                self.assertIsNone(policy.violation(f"# Guia | Regras\n{text}"))

    def test_a_ajuda_ao_lado_nao_muda_o_passo_de_acesso(self):
        """"Fale com o RH" numa frase e "clique em Enviar" na outra são coisas separadas, em qualquer ordem."""
        for help_text, action, step in itertools.product(HELP.split("|"), ACTIONS, STEPS.split("|")):
            help_text = help_text.format(c="a senha", a=action)
            for text in (f"{help_text} {step}", f"{step} {help_text}", f"{help_text}\n{step}"):
                with self.subTest(text):
                    self.assertIsNone(policy.violation(f"# Portal | Como acessar\n{text}"))

    def test_pedir_ajuda_com_a_senha_nao_e_entregar(self):
        for frame, action in itertools.product(HELP.split("|"), ACTIONS):
            for secret in ("a senha", "o PIN", "o token", "a senha do portal"):
                text = frame.format(c=secret, a=action)
                with self.subTest(text):
                    self.assertIsNone(policy.violation(f"# Portal | Ajuda\n{text}"))


if __name__ == "__main__":
    unittest.main()
