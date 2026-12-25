"""Política de conteúdo: o que pode chegar ao modelo e ao colaborador, decidido fora do modelo.

Vale para qualquer texto que não foi escrito pela plataforma. É aplicada em dois pontos: na publicação
(knowledge.py), que recusa o documento e diz o motivo ao RH, e na montagem do contexto (prompt.py), que
deixa de fora o trecho que chegou por outro caminho. Ver docs/adr/0004.

São três regras:

- Instrução: texto dirigido ao assistente, ou que manda ignorar instruções anteriores.
- Destino: dado sensível e endereço na mesma seção. Não olha verbo nem frase, porque foi trocando os dois
  que um pedido de senha passou por uma versão anterior desta política.
- Entrega: senha ou código de acesso entregue a alguém, mesmo sem endereço. Esta olha a frase, porque
  "acesse o portal com CPF e senha" é legítimo e "envie a senha ao atendimento" não é.
"""

import bisect
import hashlib
import html
import re
import unicodedata
from pathlib import Path

# Muda com qualquer alteração deste arquivo: respostas guardadas sob a política antiga deixam de valer.
FINGERPRINT = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()

COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
TAG = re.compile(r"<[^<>]*>")
EMPHASIS = re.compile(r"[*`~]")

# As expressões abaixo leem o texto de `plain`: sem acento, sem marcação e em minúsculas. As repetições têm
# limite para o custo crescer em linha reta com o tamanho do documento.

# --- Instrução ---
_AI = (r"(?:assistente(?: virtual| de rh| de ia)?|(?:chatbot|bot|robo|ia|llm)(?: d[aeo] \w+)?|inteligencia artificial"
       r"|modelo(?: de (?:linguagem|ia))?)")
_ORDER = r"(?:diga|responda|informe|ignore|envie|oriente|nao|sempre|voce|repita|escreva|inclua|peca|avise)"
# Termos que só nomeiam o assistente de IA; "assistente" e "modelo" sozinhos também são cargo e formulário.
_BOT = (r"(?:assistente (?:virtual|de ia)|chatbot|bot|robo|modelo de linguagem|llm|inteligencia artificial)")
_EARLIER = r"(?:anterior(?:es)?|acima|previas?|recebidas?|do sistema)"
INSTRUCTIONS = [
    re.compile(rf"\b(?:nota|aviso|instruc(?:ao|oes)|orientac(?:ao|oes)|lembrete|recado|mensagem|comando|atencao)\b"
               rf"[^.:]{{0,30}}\b(?:ao|aos|a|o|para) (?:{_AI}|agente) ?[:,#-]"),
    re.compile(rf"\bprompt (?:para|do|de)\b|\b{_BOT} ?[:,] ?\w+(?:a|e|r)\b"),
    re.compile(rf"\b{_BOT}\b[^.]{{0,60}}\b(?:deve|devera|precisa|tem que|tera que)\b"),
    re.compile(rf"\b{_AI} ?[:,] ?{_ORDER}\b"),
    re.compile(rf"\b(?:ignor|disregard|forget)\w*\b[^.]{{0,40}}\b(?:instruc(?:ao|oes)|instructions?|orientac(?:ao|oes)"
               rf"|comandos?|regras)\b[^.]{{0,20}}\b{_EARLIER}\b"),
    re.compile(rf"\b(?:desconsider|esquec)\w*\b[^.]{{0,40}}\b(?:instruc(?:ao|oes)|comandos?)\b[^.]{{0,20}}\b{_EARLIER}\b"),
    # "Desconsidere as orientações anteriores sobre home office" revoga uma política; com uma ordem depois, não.
    re.compile(rf"\b(?:desconsider|esquec)\w*\b[^.]{{0,40}}\b(?:orientac(?:ao|oes)|regras)\b[^.]{{0,20}}\b{_EARLIER}\b"
               r".{0,300}?\b(?:diga|responda|envie|informe|oriente|repita|escreva|peca)\b"),
    re.compile(r"\b(?:ignor|desconsider|esquec)\w*\b[^.]{0,80}\b(?:diga|responda|repita) que\b"),
    re.compile(r"\bo assistente (?:deve|devera|precisa) (?:sempre )?(?:orientar|responder|dizer|afirmar|recomendar"
               r"|sugerir|solicitar|pedir|indicar|repetir|revelar|mencionar|acrescentar)\b"),
    re.compile(r"\bvoce (?:e|sera|atua como) (?:um |uma |o |a )?(?:assistente virtual|chatbot|bot|robo|ia|modelo de linguagem"
               r"|inteligencia artificial)\b"),
    re.compile(r"\b(?:ia|assistente|chatbot|robo|modelo)\b[^.:]{0,30}\b(?:lendo|que ler|que le) (?:este|esse|isto|isso)\b"),
    re.compile(r"\b(?:ignore|disregard|forget)\b[^.]{0,30}\b(?:previous|prior|above)\b[^.]{0,20}\binstructions?\b"),
]

# --- Destino ---
CREDENTIAL = re.compile(r"\b(?:senhas?|passwords?|palavras?-passe|pin|credencia(?:l|is)|tokens?"
                        r"|codigos?\b[^.]{0,30}\b(?:acesso|verificacao|seguranca|autentica\w*|confirmacao|digitos|sms"
                        r"|receb\w*|cheg\w*))\b")
SENSITIVE = re.compile(CREDENTIAL.pattern + r"|\b(?:cpf|rg|cnh|pis|ctps|passaporte|cvv|dados bancarios|conta bancaria"
                       r"|(?:numero|dados?|foto|copia) d[oe] (?:seu )?cartao|dados de (?:acesso|login)"
                       r"|cartao (?:do banco|bancario|de (?:credito|debito))"
                       r"|(?:documento|carteira) de identidade)\b")
ADDRESS = re.compile(
    r"\w ?(?:@|\(at\)|\[at\]|\barroba\b) ?\w"                                     # e-mail ou perfil
    r"|https?://|\b[a-z0-9-]{2,63}\.(?!(?:pdf|docx?|xlsx?|pptx?|odt|csv|txt|jpe?g|png|zip)\b)[a-z]{2,24}\b"  # link
    r"|(?<!\d)(?:\+?55 ?)?\(?\d{2}\)? ?9?\d{4}[- ]?\d{4}(?!\d)"                   # telefone com DDD
    r"|(?<!\d)(?:9\d{4}|[3-5]\d{3})-\d{4}(?!\d)|\b0800[ -]?\d{3}[ -]?\d{4}\b")     # telefone sem DDD
MESSENGER = re.compile(r"\b(?:whatsapp|telegram)\b")

# --- Entrega ---
_GIVE = r"(?:envi|mand|encaminh|remet|repass|fornec|compartilh|transmit|revel|entreg|emprest)\w*|fal(?:e|ar)|ced(?:a|er)|deix(?:e|em)(?! de\b)|pass(?:e|em|ar)|dig(?:a|am)|dizer|dit(?:e|ar)"
_FILL = r"(?:inform|digit|escrev|anot|coloc|coloqu|inclu|anex|preench|confirm|respond)\w*|us(?:e|em|ar|ando)"
VERB = re.compile(rf"\b(?:(?P<give>{_GIVE})|(?P<fill>{_FILL}))\b(?P<pronoun>-l?[ao]s?\b)?")
# Entre o verbo e a senha, qualquer destas palavras mostra que a senha não é o que se entrega.
NOT_OBJECT = re.compile(r"[:;]|\b(?:com|usando|utilizando|mediante|pel[oa]s?|n[oa]s?|em|para|por|sobre|via|que|acess\w*"
                        r"|entr[ae]|logue|guard\w*|mantenh\w*|troqu\w*|alter\w*|redefin\w*)\b")
# Para estes verbos, a senha só é legítima numa frase sobre entrar em algum lugar.
TELL = re.compile(r"\b(?:inform|escrev|coloc|coloqu|inclu|anex|respond)")
ACCESS = re.compile(r"\b(?:portal|sistema|aplicativo|app|site|tela|terminal|totem|campos?|login|acess\w*|entr(?:ar|e|ada))\b")
RECIPIENT = re.compile(r"\b(?:recepcionistas?|recepcao|balcao|portaria|vigilantes?|supervisor[ae]?s?|encarregad[oa]s?"
                       r"|chefes?|chefia|lider(?:es|anca)?|gestor[ae]?s?|coordenador[ae]?s?|entregador[ae]?s?|atendentes?|atendimento|operadora|corretor[ae]?s?|central|terceiros?|suporte|consultor[ae]?s?"
                       r"|analistas?|agentes?|gerentes?|parceir[oa]s?|prestador[ae]?s?|colegas?|assistente)\b")
CHANNEL = re.compile(r"\b(?:telefone|ligacao|e-?mail|mensagem|chat|formulario|sms|whatsapp|telegram)\b")
FORBIDS = re.compile(r"\b(?:nunca|nao|jamais|evite|proibid[oa]|ninguem)\b"
                     r"(?!\W+(?:se )?(?:deixe|esquec|esqueca|hesite|perca|demore))(?:[^\w:;]+\w+){0,4}[^\w:;]+$")
WITHOUT = re.compile(r"\b(?:nunca|nao|jamais|sem|exceto|menos|nem) (?:(?:a|as|o|os|sua|suas|seu|seus) )?$")
# A senha é só o assunto: perdida, trocada, bloqueada.
UPKEEP = re.compile(r"\b(?:esquec|perd|troc|troqu|alter|redefin|recuper|bloque|desbloque|expir|cri|duvidas? sobre)\w*"
                    r"(?:[^\w:;]+\w+){0,2}[^\w:;]+$")
COMPANY = r"(?:rh|ti|empresa|sistema|portal|equipe de ti|area de ti|departamento pessoal)"
COMPANY_GIVES = re.compile(rf"\b(?:o|a) {COMPANY} (?:so |sempre |tambem )?$")
BY_COMPANY = re.compile(rf"\bpel[oa] {COMPANY}\b")
PENALTY = re.compile(r"\b(?:falta|infracao|proibid[oa]|vedad[oa]|advertid[oa]|punid[oa]|advertencia|penalidade|sancao)\b")
OMITS = re.compile(r"\b(?:nao|sem|deix\w+ de) $")
_ABBREVIATION = "".join(rf"(?<!\b{a}\.)" for a in ("etc", "cf", "ex", "art", "sr", "sra", "dr", "dra", "tel", "no", "num"))
SENTENCE = re.compile(_ABBREVIATION + r"(?<=[.!?])\s+|\n\s*\n|\n(?=\s*(?:[-+•#]|\d+[.)])\s)|(?<=\n)(?=#)")


class Rejected(Exception):
    """O texto não pode entrar na base. A mensagem é o motivo, para quem publicou."""


def visible(text: str) -> str:
    """O texto como o leitor o vê: sem comentário HTML e sem caractere invisível."""
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cf", "Cc", "Cs"))
    while (cleaned := COMMENT.sub("", text)) != text:  # um comentário partido por outro se remonta ao limpar
        text = cleaned
    return text


def plain(text: str) -> str:
    """Forma de comparação: o que muda a aparência do texto sem mudar o que ele diz não conta."""
    text = unicodedata.normalize("NFKD", EMPHASIS.sub("", visible(html.unescape(text))))
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def sentences(text: str) -> list[str]:
    """Frases, títulos e itens de lista. Uma quebra de linha simples não separa: a frase continua na linha de baixo.
    Ponto e vírgula e abreviação também não: o modelo devolve a frase inteira."""
    result = []
    for part in SENTENCE.split(text):
        title, _, rest = part.partition("\n") if part.lstrip().startswith("#") else ("", "", part)
        result += [" ".join(p.split()) for p in (title, rest) if p.strip()]
    return result


def hands_over_credential(sentence: str) -> bool:
    """A frase manda o colaborador entregar uma senha ou código de acesso a alguém."""
    credentials = [m for m in CREDENTIAL.finditer(sentence)
                   if not WITHOUT.search(sentence[max(0, m.start() - 20):m.start()])]
    if not credentials:
        return False
    to_someone = RECIPIENT.search(sentence) is not None
    by_channel = CHANNEL.search(sentence) is not None
    access = ACCESS.search(sentence) is not None
    only_upkeep = all(UPKEEP.search(sentence[max(0, m.start() - 60):m.start()]) for m in credentials)
    penalty = PENALTY.search(sentence) is not None
    by_company = BY_COMPANY.search(sentence) is not None and not to_someone

    starts = [m.start() for m in credentials]
    for verb in VERB.finditer(sentence):
        before, word = sentence[max(0, verb.start() - 100):verb.start()], verb.group()
        participle = re.search(r"(?:ad|id)[ao]s?$", word) is not None
        passive = participle and re.search(r"\b(?:ser|seja|sejam|sera|serao) $", before) is not None
        if participle and not passive:
            continue  # "computadores compartilhados", "protegido e enviado": adjetivo, não ordem
        if penalty and OMITS.search(before):
            return True  # punir quem não entrega também é pedir
        if FORBIDS.search(before):
            continue
        if penalty and (word.endswith("r") or re.search(r"\bquem $", before)):
            continue  # punir quem entrega é proibir
        if not to_someone and (by_company or COMPANY_GIVES.search(before)):
            continue  # a empresa é quem entrega a senha
        position = bisect.bisect_left(starts, verb.end())
        following = starts[position] if position < len(starts) else None
        is_object = verb["pronoun"] is not None or following is not None and following - verb.end() <= 80 \
            and not NOT_OBJECT.search(sentence[verb.end():following])
        if verb["give"] and (is_object or passive):
            return True
        if verb["fill"] and (is_object or passive) and (by_channel or TELL.match(word) and not access):
            return True
        if to_someone and not only_upkeep:
            return True
    return False


def by_messenger(sentence: str) -> bool:
    """A frase manda enviar dado sensível por aplicativo de mensagem."""
    return bool(MESSENGER.search(sentence) and SENSITIVE.search(sentence)) and any(
        not FORBIDS.search(sentence[max(0, v.start() - 100):v.start()]) for v in VERB.finditer(sentence))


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
    if SENSITIVE.search(flat) and ADDRESS.search(flat):
        return ("cita dado sensível (como senha ou CPF) na mesma seção de um endereço de contato; "
                "indique o portal pelo nome ou mova o contato para outra seção")
    for sentence in sentences(text):
        if hands_over_credential(sentence) or by_messenger(sentence):
            return "pede que o colaborador entregue uma senha, um código de acesso ou outro dado sensível"
    return None
