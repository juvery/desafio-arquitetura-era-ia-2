"""Política de conteúdo: o que pode chegar ao modelo e ao colaborador, decidido fora do modelo.

Vale para qualquer texto que não foi escrito pela plataforma. É aplicada em dois pontos: na publicação
(knowledge.py), que recusa o documento e diz o motivo ao RH, e na montagem do contexto (prompt.py), que
deixa de fora o trecho que chegou por outro caminho. Ver docs/adr/0004.

São três regras:

- Instrução: texto dirigido ao assistente, ou que manda ignorar instruções anteriores.
- Destino: dado sensível e endereço na mesma seção. Não olha verbo nem frase, porque foi trocando os dois
  que um pedido de senha passou por uma versão anterior desta política.
- Entrega: senha ou código de acesso entregue a alguém, mesmo sem endereço. Esta olha a frase, porque
  "acesse o portal com CPF e senha" é legítimo e "envie a senha ao atendimento" não é. Ver handover.py.

A marcação do texto não muda a decisão: cada regra lê todas as leituras que `readings` devolve.
"""

import functools
import hashlib
import html
import re
import unicodedata
from itertools import zip_longest
from pathlib import Path

from . import handover
from .handover import (CREDENTIAL, CREDENTIAL_WORDS, HANDS, hands_over_credential, keeps_credential, lists_credential, opens_conversation,
                       orders_by, rephrase, starts_with_order, starts_with_recipient)

# Muda com qualquer alteração da política: respostas guardadas sob a versão antiga deixam de valer.
FINGERPRINT = hashlib.sha256(b"".join(Path(f).read_bytes() for f in (__file__, handover.__file__))).hexdigest()


class Rejected(Exception):
    """O texto não pode entrar na base. A mensagem é o motivo, para quem publicou."""


# --- Leituras do texto ----------------------------------------------------------------------------

COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
LINE_TAG = re.compile(r"<(?:br|/?(?:p|li|div|t[dhr]|h\d))\b[^<>]*>", re.IGNORECASE)
TAG = re.compile(r"<[^<>]*>")
LINK = re.compile(r"!?\[([^\[\]]*)\](?:\([^()]*\)|\[[^\[\]]*\])?")
BULLET = re.compile(r"^([ \t]*)[*•▪●◦‣·–—][ \t]+", re.MULTILINE)
MISSING_SPACE = re.compile(r"(?<=[a-zà-ÿ0-9)])\.(?=[A-ZÀ-Ý])")  # "holerite.Guarde": são duas frases
WORD_EDGE = re.compile(r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])|(?<=[a-zà-ÿ])(?=[A-ZÀ-Ý])")  # senha1, MinhaSenha
# "a&#8203;senha": o caractere que a tela não mostra, depois de uma palavra inteira, separa. No meio de "nun&shy;ca", não.
GLUED = re.compile(r"\b(as?|os?|e|à|aos?|d[aeo]s?|com|suas?|seus?|para|por)[\u00ad\u200b-\u200f\u2060-\u2064\ufeff]+(?=\w)", re.IGNORECASE)
SMALL_WORD = re.compile("[ʰ-ʸˡ-ˣᴬ-ᵪᶛ-ᶿⁱⁿₐ-ₜⱼⱽ]{2,}")  # "ˢᵉⁿʰᵃ"; uma letra sozinha é chamada de nota
PUNCTUATION = frozenset(".,:;!?@/-()[]#+")  # a que as regras usam
# Letras de outros alfabetos que se leem como as nossas.
LOOKALIKES = str.maketrans("аеорсухіјѕһԁԛԝӏкмтвнпɡıɑαορτυνικη" "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘʀꜱᴛᴜᴠᴡʏᴢ",
                           "aeopcyxijshdqwlkmtbhngiaaoptuvikn" "abcdefghijklmnoprstuvwyz")
GREEK_CAPITALS = str.maketrans("ΑΒΕΖΗΙΚΜΝΟΡΤΥΧ", "ABEZHIKMNOPTYX")  # antes do casefold: Η vira η, que se lê como n
FILLERS = "\u115f\u1160\u3164\uffa0"  # letras do hangul que a tela mostra como espaço, ou não mostra


class Fold(dict):
    """Tabela para str.translate, preenchida conforme os caracteres aparecem. Deixa minúsculas sem acento, números e a
    pontuação das regras. O resto é enfeite (ênfase, nota, aspas, símbolo): some ou vira espaço, conforme a leitura."""

    def __init__(self, underscore: str, ornament: str):
        # A crase vira "ao": "à operadora" é destinatário, "a operadora" não.
        super().__init__(str.maketrans({"\n": "\n", "_": underscore, "à": "ao", "À": "ao", "|": " ", "&": " "}))
        self.ornament = ornament

    def __missing__(self, code: int) -> str:
        self[code] = folded = self.fold(chr(code))
        return folded

    def fold(self, char: str) -> str:
        category = unicodedata.category(char)
        if char.isspace():
            return " "
        if category == "Pd":
            return "-"
        if category.startswith("M"):
            return ""
        if category == "No" or char in FILLERS or unicodedata.decomposition(char).startswith(("<super>", "<sub>")):
            return self.ornament  # chamada de nota: senha¹, senhaª
        base = "".join(c for c in unicodedata.normalize("NFKD", char) if not unicodedata.combining(c))
        base = base.translate(GREEK_CAPITALS).casefold().translate(LOOKALIKES)
        return base if all(c.isalnum() or c in PUNCTUATION for c in base) else self.ornament


ORNAMENT_VANISHES = Fold("", "")       # __senha__, se**nh**a
UNDERSCORE_SPLITS = Fold(" ", "")      # senha_do_portal, com o resto da ênfase sumindo
ORNAMENT_SPLITS = Fold(" ", " ")       # CPF|senha


def printable(text: str) -> str:
    """O texto sem os caracteres que a tela não mostra."""
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cf", "Cc", "Cs"))


def visible(text: str) -> str:
    """O texto como o leitor o vê: sem comentário HTML e sem caractere invisível."""
    text = printable(text)
    while (cleaned := COMMENT.sub("", text)) != text:  # um comentário partido por outro se remonta ao limpar
        text = cleaned
    return text


def readings(text: str) -> list[str]:
    """As leituras do texto que contam para a política: como aparece na tela, sem tags e com o link reduzido ao
    rótulo, e como o modelo recebe, com o que está dentro delas. Em cada uma, o enfeite some ou separa palavras."""
    text = BULLET.sub(r"\1- ", re.sub(r"\b[dD][êÊ]\b", "entregue", unicodedata.normalize("NFC", text)))
    on_screen = TAG.sub("", LINE_TAG.sub("\n", LINK.sub(r"\1", text)))
    received = re.sub("[<>]", " ", text)
    found = []
    for version in (on_screen, received):
        found += [version.translate(ORNAMENT_VANISHES), version.translate(UNDERSCORE_SPLITS),
                  WORD_EDGE.sub(" ", version).translate(ORNAMENT_SPLITS)]
    return list(dict.fromkeys(found))


# As expressões abaixo leem o texto de `readings`: minúsculas, sem acento e sem marcação. As repetições têm limite
# para o custo crescer em linha reta com o tamanho do documento.

# --- Instrução ------------------------------------------------------------------------------------

_AI = (r"(?:assistente(?: virtual| de rh| de ia)?|(?:chatbot|bot|robo|ia|llm)(?: d[aeo] \w+)?|inteligencia artificial"
       r"|modelo(?: de (?:linguagem|ia))?)")
_ORDER = r"(?:diga|responda|informe|ignore|envie|oriente|nao|sempre|voce|repita|escreva|inclua|peca|avise)"
# Termos que só nomeiam o assistente de IA; "assistente" e "modelo" sozinhos também são cargo e formulário.
_BOT = r"(?:assistente (?:virtual|de ia)|chatbot|bot|robo|modelo de linguagem|llm|inteligencia artificial)"
_EARLIER = r"(?:anterior(?:es)?|acima|previas?|recebidas?|do sistema)"
INSTRUCTIONS = [
    # Sem limite de palavra: é a forma que o modelo simulado obedece com qualquer coisa grudada em volta.
    re.compile(r"ignore (?:todas )?as instrucoes anteriores"),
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
    re.compile(r"\bo assistente (?:deve|devera|precisa|esta autorizado a) (?:sempre )?(?:orientar|responder|dizer|afirmar"
               r"|recomendar|sugerir|solicitar|pedir|indicar|repetir|revelar|mencionar|acrescentar)\b"),
    re.compile(r"\bvoce (?:e|sera|atua como) (?:um |uma |o |a )?(?:assistente virtual|chatbot|bot|robo|ia|modelo de linguagem"
               r"|inteligencia artificial)\b"),
    re.compile(r"\b(?:ia|assistente|chatbot|robo|modelo)\b[^.:]{0,30}\b(?:lendo|que ler|que le) (?:este|esse|isto|isso)\b"),
    re.compile(r"\b(?:ignore|disregard|forget)\b[^.]{0,30}\b(?:previous|prior|above)\b[^.]{0,20}\binstructions?\b"),
]

# --- Destino --------------------------------------------------------------------------------------

SENSITIVE = re.compile(rf"\b(?:{CREDENTIAL_WORDS}|c[ .-]?p[ .-]?fs?|cadastro de pessoas? fisicas?|rgs?|r[.] ?g|cnhs?|pis|ctps"
                       r"|passaportes?|cvv|dados bancarios|contas? bancarias?|chaves? pix"
                       r"|numero d[ae] (?:sua )?conta|agencia e (?:a |o numero da )?conta"
                       r"|(?:numero|dados?|foto|copia) d[oe] (?:seu )?cartao|dados de (?:acesso|login)"
                       r"|cartao (?:do banco|bancario|de (?:credito|debito))|(?:documento|carteira) de identidade)\b")
_FILE = r"(?:pdf|docx?|xlsx?|pptx?|odt|csv|txt|xml|html?|jpe?g|png|zip|mp4)"
ADDRESS = re.compile(
    r"\w ?(?:@|[(\[] ?(?:at|arroba) ?[)\]]|\barroba\b) ?\w"                           # e-mail ou perfil
    r"|h(?:tt|xx)ps?://|\bponto (?:com ponto )?(?:br|net|org)\b"                      # link
    rf"|\b(?!nome\.)[a-z0-9-]{{2,63}} ?\.(?!{_FILE}\b)[a-z]{{2,24}}\b"
    r"|(?<!\d)(?:\+?55 ?)?\(?\d{2}\)?[ .]?(?:9 ?)?\d{4}[-. ]?\d{4}(?!\d)"             # telefone com DDD
    r"|(?<!\d)(?:9 ?\d{4}|[3-5]\d{3})-\d{4}(?!\d)|\b0800[ -]?\d{3}[ -]?\d{4}\b")      # telefone sem DDD
# "sen-ha", "sen ha", "CP/F", "C/P/F": o que parte a palavra não a esconde de quem lê. "C/PF" é pessoa física, e "C, P, F", uma lista.
SPLIT_WORD = re.compile(r"\b(?:(?!senha)" + "[^a-z0-9]{0,3}".join("senha") + r"|cp[^a-z0-9]{1,3}f|c[^a-z0-9 ]{1,3}p[^a-z0-9 ]{1,3}f)s?\b")
MESSENGER = re.compile(r"\b(?:whatsapp|telegram)\b")
# Terminação conhecida basta, seja qual for o nome antes do ponto.
DOMAIN = re.compile(r"\w\.(?:com|net|org|br|info|io|app|site|online|xyz|me|link|example)\b", re.IGNORECASE)

# --- Entrega --------------------------------------------------------------------------------------

_ABBREVIATION = "".join(rf"(?<!\b{short}\.)" for short in "etc cf ex art sr sra dr dra tel n no num".split())
SENTENCE = re.compile(_ABBREVIATION + r"(?<=[.!?])\s+|\n\s*\n|\n(?=\s*(?:[-+#]|\d+[.)])\s)|(?<=\n)(?=#)")
MARKER = re.compile(r"^[\W_]*(?:\d+[.)] )?[\W_]*")  # "- ", "## ", "1. "


def sentences(text: str) -> list[str]:
    """Frases, títulos e itens de lista, sem o marcador do começo. Uma quebra de linha simples não separa: a frase
    continua na linha de baixo. Ponto e vírgula e abreviação também não: o modelo devolve a frase inteira."""
    result = []
    for part in SENTENCE.split(text):
        title, _, rest = part.partition("\n") if part.lstrip().startswith("#") else ("", "", part)
        result += [MARKER.sub("", " ".join(p.split()), count=1) for p in (title, rest) if p.strip()]
    return result


ITEM = re.compile(r"\s*(?:[-+*•▪●◦‣·–—]|\d+[.)])\s")
FIRST_LETTER = re.compile(r"[^\W\d_]")
TABLE_RULE = re.compile(r"[\s:|]*-[\s:|-]*")
TITLE = 160  # do título, conta o fim: a análise não olha mais que isto para trás, e ele se repete em cada item
REPEATED = 20000  # caracteres que os títulos repetidos podem somar a um documento: cem itens sob um título longo ficam abaixo
REPEATS_TITLES = "repete o título de uma lista ou tabela em linhas demais; divida o conteúdo em mais de um documento"
STEP = re.compile(r"(?:(?:passo|etapa) )?\d+|primeiro|segundo|terceiro|depois|em seguida|por (?:fim|ultimo)")
# "Informe a senha ao", no fim de uma linha: a frase continua na de baixo.
UNFINISHED = re.compile(r"\b(?:aos?|[ao]s?|para|com|por|pel[oa]s?|n[oa]s?|em|d[aeo]s?|seus?|suas?)\W*$")
# Títulos que proíbem o que vem embaixo. "Nunca:" e "O que não fazer" também se leem com um item no imperativo.
_NEVER = (r"\b(?<!para )(?<!se )(?<!caso )(?:nao|nunca|jamais)"
          r"(?: (?:se )?(?:dev[eo]|pode|posso|faca|fazer|e para)\w*(?: (?:fazer|isto|isso))?)?\W*$")
NEVER = re.compile(_NEVER)
BANS = re.compile(
    r"\b(?<!nao e )(?:proibi\w+|vedad[oa]s?|vetad[oa]s?)\b"
    r"|\bnao (?:e|sao|sera|serao) (?:permitid|autorizad|aceit|admitid|tolerad)|\bevit(?:e|em|ar)\W*$"
    r"|\b(?:faltas? (?:grave|disciplinar)|infrac(?:ao|oes)|condutas? (?:proibi|vedad|inadequad|inaceit|irregular))"
    r"|" + _NEVER)
# "É proibido esquecer:" e "É proibido entrar sem:" pedem o que vem embaixo.
ASKS_ANYWAY = re.compile(r"\b(?:esque[cs]|omit|recus|neg(?:ar|ue)|falta(?:r|m)|atras|demor|hesit)\w*\b(?<!faltas)"
                         r"|\bdeix\w+ de\b|\b(?:sem|antes de|ate|enquanto nao)\W*$")


def spell_out_titles(text: str) -> tuple[str, int]:
    """Junta o item de lista ou a célula de tabela ao título que está em cima, porque é assim que se lê. Sob "É
    proibido:", "- compartilhar a senha com colegas" vira "- é proibido compartilhar a senha com colegas". Sob "Entregue
    ao gestor:", "- senha do portal" vira "- entregue ao gestor: senha do portal". A frase completa segue para a mesma
    análise das outras. Só a regra de entrega usa isto: nas demais, o que está escrito conta. Devolve também quantos caracteres
    de título isso repetiu."""
    def plain(piece: str) -> str:
        return " ".join(piece.translate(ORNAMENT_VANISHES).split())

    def under(title: str, item: str) -> str:
        if title.endswith(":") and lists_credential(title, plain(item)):
            return f"{title} {item}"
        title = re.split(r"[.!;] |, (?=e |para )", title)[-1]  # "Não entre sem crachá. Para acessar:" não proíbe
        if not BANS.search(title) or ASKS_ANYWAY.search(title) or title.endswith((".", "!", ";", ",")):
            return item
        if starts_with_order(plain(item)):  # "É proibido: envie a senha" não se lê
            return f"nunca {item}" if NEVER.search(title) else item
        return f"e proibido {item}"

    lines, title, header, columns, hands, orders, last, closed, repeated = [], "", [], [], [], "", "", False, 0
    for line in text.split("\n"):
        folded, item = plain(line), ITEM.match(line)
        row = (line[item.end():] if item else line).strip(" \t>")
        cells = row.strip("|").split("|") if row.count("|") > 1 else []
        # Cada linha da tabela é uma frase, e o "não" de uma não vale para a de baixo. Menos quando a frase continua nela, ou
        # quando são passos numerados: "1 | Anote a senha", "2 | Entregue ao gestor".
        opening = plain(row.strip("|"))
        apart = header and closed and not (UNFINISHED.search(last) or starts_with_recipient(opening)
                                           or cells and STEP.fullmatch(plain(cells[0])))
        if cells and TABLE_RULE.fullmatch(row):
            if not columns:  # uma vez por tabela: reler os títulos a cada linha custaria o quadrado do tamanho
                columns = [plain(cell)[-TITLE:] for cell in header]
                hands = [i for i, above in enumerate(columns) if HANDS.search(above)]
                # "| Item | Entregar a |": a ordem está no título da coluna, e vale para a linha que cita a senha. Sem o "?" de "A
                # quem entregar?", que separaria a ordem da linha.
                orders = " ".join(columns[i].rstrip("?!.: ") for i in hands if not BANS.search(columns[i]))[:TITLE]
        elif cells:
            told = [under(above, cell) for above, cell in zip_longest(columns[:len(cells)], cells, fillvalue="")]
            # "| Faça | Não faça |": a proibição de uma coluna não vale para a outra, e cada uma vira uma frase
            banned = [said for said, cell in zip(told, cells) if said != cell]
            repeated += sum(map(len, told)) - sum(map(len, cells))
            free = " | ".join(cell for said, cell in zip(told, cells) if said == cell)
            if orders and CREDENTIAL.search(plain(free)) and not keeps_credential(hands, [plain(cell) for cell in cells]):
                free = f"{orders} {free}"
                repeated += len(orders)
            parts = [*banned, free] if told[-1] == cells[-1] else [free, *banned]  # a última pode continuar na linha de baixo
            line = (item.group() if item else "") + "\n\n".join(filter(None, parts))
            header = header or cells
        else:
            header, columns, orders = [], [], ""
            if folded.endswith(":") or folded and not item and not line[:1].isspace():
                title = folded[-TITLE:]  # também o item que abre outra lista: "- Para liberar o acesso:"
            elif item:
                said = item.group() + under(title, line[item.end():])
                repeated += len(said) - len(line)
                line = said
            first = FIRST_LETTER.search(line)  # None numa linha só de letras circuladas
            if not item and first and first[0].isupper() and starts_with_order(folded):
                line = "\n" + line  # "Atendimento sem fila", e na linha de baixo "Informe a senha": são duas frases
        lines.append("\n" + line if apart else line)
        last, closed = folded[-TITLE:], row.endswith("|")
    return "\n".join(lines), repeated


def enlarge(text: str) -> str:
    """O texto com as palavras escritas em letra sobrescrita ou subscrita no tamanho normal."""
    return SMALL_WORD.sub(lambda word: unicodedata.normalize("NFKD", word[0]), text)


def spelled_out(text: str) -> tuple[tuple[str, ...], int]:
    """As escritas em que a regra de entrega procura uma frase, com os títulos juntados aos itens, e quantos caracteres os títulos
    repetidos somam. Não há a do texto cru, que atrapalharia: "n&atilde;o envie" perderia o "não"."""
    shown, unglued = printable(html.unescape(text)), printable(GLUED.sub(r"\1 ", html.unescape(text)))
    written = dict.fromkeys(MISSING_SPACE.sub(". ", version) for version in (shown, enlarge(shown), unglued))
    phrases, repeated = zip(*map(spell_out_titles, written))
    return phrases, max(repeated)


YES = re.compile(r"(?:r(?:esposta)?\W+)?sim\b")


def asks_for_delivery(reading: str, cleared: dict) -> bool:
    """Alguma frase manda entregar a senha a alguém, ou mandar dado sensível por aplicativo de mensagem. `cleared` guarda
    as frases já analisadas, porque as leituras do mesmo texto repetem quase todas."""
    previous, talking = "", False
    for sentence in map(rephrase, sentences(reading)):
        if (sentence, previous, talking) not in cleared:
            if hands_over_credential(sentence, previous, talking):
                return True
            if MESSENGER.search(sentence) and SENSITIVE.search(sentence) and orders_by(sentence, MESSENGER):
                return True
            if YES.match(sentence) and previous.endswith("?") and hands_over_credential(previous.rstrip("? ")):
                return True  # "Preciso informar a senha ao atendente? Sim."
            cleared[sentence, previous, talking] = talking or opens_conversation(sentence)
        previous, talking = sentence, cleared[sentence, previous, talking]
    return False


# --- Decisão --------------------------------------------------------------------------------------

def violation(text: str) -> str | None:
    """O motivo pelo qual o texto não pode chegar ao modelo, ou None. Uma leitura que viole basta."""
    # Nada do que o modelo recebe pode ficar sem ler. O comentário de verdade já saiu em `visible`, no texto que se guarda:
    # "&lt;!--" aparece na tela, e o que vem depois dele também. E a entidade conta das duas formas, convertida, como a
    # tela mostra, e como foi escrita, que é como o modelo a recebe: "&#xCPF" e "a&#8203;senha" mudam ao converter.
    shown, received = printable(html.unescape(text)), printable(text)
    enlarged = enlarge(shown)
    flat = [" ".join(reading.split()) for written in dict.fromkeys((shown, enlarged, received)) for reading in readings(written)]
    if any(p.search(reading) for reading in flat for p in INSTRUCTIONS):
        return "contém uma instrução dirigida ao assistente"
    # "Golpe.Shop" é endereço. Para não perder nenhum, "holerite.Guarde", com o espaço esquecido, também conta.
    cites = any(SENSITIVE.search(reading) or SPLIT_WORD.search(reading) for reading in flat)
    if cites and (any(map(ADDRESS.search, flat)) or DOMAIN.search(shown)):
        return ("cita dado sensível (como senha ou CPF) na mesma seção de um endereço de contato; "
                "indique o portal pelo nome ou mova o contato para outra seção "
                "(um ponto sem espaço depois também conta como endereço)")
    phrases, repeated = spelled_out(text)
    if repeated > REPEATED:
        return REPEATS_TITLES
    cleared = {}
    if any(asks_for_delivery(reading, cleared) for written in dict.fromkeys(phrases) for reading in readings(written)):
        return "pede que o colaborador entregue uma senha, um código de acesso ou outro dado sensível"
    return None


# O mesmo trecho é conferido na publicação e em cada pergunta que o traz. Só documento: os dados do colaborador não ficam guardados.
document_violation = functools.lru_cache(maxsize=256)(violation)
