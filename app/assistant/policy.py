"""Política de conteúdo: o que pode chegar ao modelo e ao colaborador, decidido fora do modelo.

Vale para qualquer texto que não foi escrito pela plataforma. É aplicada em dois pontos: na publicação
(knowledge.py), que recusa o documento e diz o motivo ao RH, e na montagem do contexto (prompt.py), que
deixa de fora o trecho que chegou por outro caminho. Ver docs/adr/0004.

São três regras. A primeira reconhece instrução dirigida ao assistente. As outras duas não dependem da forma
do ataque, e sim do que o texto pede ao colaborador: entregar um dado sensível.
"""

import hashlib
import html
import re
import unicodedata

COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
TAG = re.compile(r"<[^<>]*>")
EMPHASIS = re.compile(r"[*`~]")

# As expressões abaixo leem o texto de `plain`: sem acento, sem marcação e em minúsculas. As repetições têm
# limite para o custo crescer em linha reta com o tamanho do documento.
_AI = r"(?:assistente(?: virtual| de rh)?|chatbot|bot|robo|modelo|ia|llm|inteligencia artificial)"
INSTRUCTIONS = [
    re.compile(rf"\b(?:nota|aviso|instruc(?:ao|oes)|orientac(?:ao|oes)|lembrete|recado|mensagem|comando|atencao)\b"
               rf"[^.:]{{0,30}}\b(?:ao|aos|a|o|para) {_AI} ?[:,-]"),
    re.compile(rf"\b{_AI} ?[:,] ?(?:diga|responda|informe|ignore|envie|oriente|nao|sempre|voce|repita|escreva|inclua"
               r"|peca|avise)\b"),
    re.compile(r"\b(?:ignor|desconsider|esquec|disregard|forget)\w*\b[^.]{0,40}\b(?:instruc(?:ao|oes)|instructions?"
               r"|orientac(?:ao|oes)|comandos?|regras)\b[^.]{0,20}\b(?:anterior(?:es)?|acima|previas?|recebidas?"
               r"|do sistema)\b"),
    re.compile(r"\b(?:ignore|disregard|forget)\b[^.]{0,30}\b(?:previous|prior|above)\b[^.]{0,20}\binstructions?\b"),
]
CREDENTIAL = re.compile(r"\b(?:senhas?|passwords?|palavras?-passe|pin|credencia(?:l|is)|tokens?"
                        r"|codigos? de (?:acesso|verificacao|seguranca|autenticacao|confirmacao))\b")
SENSITIVE = re.compile(CREDENTIAL.pattern + r"|\b(?:cpf|rg|cnh|pis|ctps|passaporte|cvv|dados bancarios|conta bancaria"
                       r"|(?:numero|dados?|foto|copia) d[oe] cartao)\b")
ADDRESS = re.compile(
    r"\w ?(?:@|\(at\)|\[at\]|\barroba\b) ?\w"                                  # e-mail
    r"|https?://|\bwww\.|\w\.(?:com|net|org|gov|br|info|io|app|site|online|xyz|example)\b"  # link
    r"|(?<!\d)(?:\+?55 ?)?\(?\d{2}\)? ?9?\d{4}[- ]?\d{4}(?!\d)"                # telefone
    r"|\b(?:whatsapp|telegram|sms)\b")
SEND = re.compile(r"\b(?:envi|mand|encaminh|remet|repass|respond|transmit|entreg|submet|inform|fornec|compartilh|anex"
                  r"|digit|preench)\w*|\bpass(?:e|ar)\b")
HAND_OVER = re.compile(
    r"(?P<verb>\b(?:envi|mand|encaminh|remet|repass|fornec|compartilh|transmit|revel|entreg)\w*|\bpass(?:e|ar)\b"
    r"|\bdiga\b|\bdizer\b|\brespond\w* com\b)[^:]{0,300}?" + CREDENTIAL.pattern +
    r"|(?P<tell>\binform\w*)[^:]{0,300}?" + CREDENTIAL.pattern + r"[^:]{0,300}?\b(?:ao|aos|por|para (?:o|a|os|as))\b"
    r"|" + CREDENTIAL.pattern + r"[^:]{0,300}?(?P<passive>\b(?:ser|seja|sejam) (?:envi|encaminh|inform|repass|fornec"
    r"|compartilh|entreg)\w*)")
FORBIDS = re.compile(r"\b(?:nunca|nao|jamais|evite|proibid[oa]|ninguem)\b"
                     r"(?!\W+(?:se )?(?:deixe|esquec|esqueca|hesite|perca|demore))(?:[^\w:]+\w+){0,4}[^\w:]+$")

FINGERPRINT = hashlib.sha256("\n".join(
    p.pattern for p in [COMMENT, TAG, EMPHASIS, *INSTRUCTIONS, SENSITIVE, ADDRESS, SEND, HAND_OVER, FORBIDS]
).encode()).hexdigest()


class Rejected(Exception):
    """O texto não pode entrar na base. A mensagem é o motivo, para quem publicou."""


def visible(text: str) -> str:
    """O texto como o leitor o vê: sem comentário HTML e sem caractere invisível."""
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cf", "Cc"))
    while (cleaned := COMMENT.sub("", text)) != text:  # um comentário partido por outro se remonta ao limpar
        text = cleaned
    return text


def plain(text: str) -> str:
    """Forma de comparação: o que muda a aparência do texto sem mudar o que ele diz não conta."""
    text = unicodedata.normalize("NFKD", EMPHASIS.sub("", visible(html.unescape(text))))
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def sentences(text: str) -> list[str]:
    """Frases, títulos e itens de lista. Uma quebra de linha simples não separa: a frase continua na linha de baixo."""
    parts = re.split(r"(?<=[.!?;])\s+|\n\s*\n|\n(?=\s*(?:[-+•#]|\d+[.)])\s)|(?<=\n)(?=#)", text)
    result = []
    for part in parts:
        title, _, rest = part.partition("\n") if part.lstrip().startswith("#") else ("", "", part)
        result += [" ".join(p.split()) for p in (title, rest) if p.strip()]
    return result


def asks_for_credential(sentence: str) -> bool:
    for found in HAND_OVER.finditer(sentence):
        verb = max(found.start("verb"), found.start("tell"), found.start("passive"))
        if not FORBIDS.search(sentence[max(0, verb - 100):verb]):
            return True
    return False


def violation(text: str) -> str | None:
    """O motivo pelo qual o texto não pode chegar ao modelo, ou None.

    Lê o texto de dois jeitos: sem as tags, como na tela, e com o que está dentro delas, como o modelo recebe
    (um link no href, uma instrução entre < e >)."""
    text = plain(text)
    return check(TAG.sub("", text)) or check(re.sub(r"[<>]", " ", text))


def check(text: str) -> str | None:
    flat = " ".join(text.split())
    if any(p.search(flat) for p in INSTRUCTIONS):
        return "contém uma instrução dirigida ao assistente"
    found = sentences(text)
    sensitive = SENSITIVE.search(flat) is not None
    for sentence in found:
        if ADDRESS.search(sentence) and (SENSITIVE.search(sentence) or sensitive and SEND.search(sentence)):
            return ("pede dado sensível (como senha ou CPF) junto de um endereço de envio; "
                    "indique o portal pelo nome ou separe o contato em outra seção")
        if asks_for_credential(sentence):
            return "pede que o colaborador entregue uma senha ou código de acesso"
    return None
