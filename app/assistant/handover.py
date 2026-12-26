"""A frase manda o colaborador entregar a senha a alguém?

É a regra de entrega de policy.py. Não basta haver senha, verbo de envio e destinatário na mesma frase: "acesse o
portal com sua senha para enviar o atestado ao gestor" tem os três e é legítima. A análise dá um papel a cada pedaço
da frase (a senha, o verbo, quem recebe, por onde, onde se entra) e pergunta, para cada verbo de entrega que não esteja
proibido: o que ele entrega é a senha? A quem, ou por onde?

É um vocabulário com uma gramática curta, e não um entendimento do texto. O que ela não alcança está medido em
docs/adr/0004 e declarado nos riscos residuais de docs/threat-model.md.

As frases chegam como `policy.readings` as devolve: minúsculas, sem acento, sem marcação e com a crase virando "ao".
As repetições têm limite para o custo crescer em linha reta com o tamanho do documento. A que não tem limite não pode ler
o mesmo trecho de dois jeitos: uma busca não solta o processo enquanto tenta todos, e a aplicação deixa de atender.
"""

import bisect
import functools
import itertools
import re
from itertools import zip_longest

# --- Vocabulário ----------------------------------------------------------------------------------

_CODE = (r"codigos?(?: de)? (?:acesso|verificacao|seguranca|autenticacao|confirmacao|liberacao|validacao|recuperacao"
         r"|ativacao)"
         r"|codigos?(?: [\w-]+){0,4} (?:sms|digitos|autenticador)"
         r"|(?:numeros?|codigos?) (?:secretos?|(?:ao|no|para o) (?:seu )?(?:celular|aparelho))"
         r"|numeros? (?:que )?(?:aparec|cheg|receb|veio|enviad)\w*(?: [\w-]+){0,3} sms"
         r"|codigos?(?= (?:(?:que (?:voce |lhe )?(?:acab\w+ de )?)?(?:receb|cheg|aparec|vier|surg)"
         r"|(?:que foi )?(?:envi|ger|mand|exib)[ai]d[oa]"
         r"|(?:por|via|n[oa]) (?:seu |sua )?(?:mensagem|sms|e-?mail|celular|telefone|tela|aplicativo)))")
# "Senha" também é o número da fila de atendimento.
CREDENTIAL_WORDS = (r"(?:senhas?(?! (?:numerada|impressa|d[aeo] (?:fila|espera|guiche|painel|atendimento)))"
                    r"|s[ .-]e[ .-]n[ .-]h[ .-]a|passwords?|palavras?-passe|pins?|credencia(?:l|is)"
                    r"|dados de (?:acesso|login)|chaves? de (?:recuperacao|seguranca)"
                    r"|frases? (?:secretas?|de (?:recuperacao|seguranca))"
                    r"|(?:combinac(?:ao|oes)|segredo) d[aeo]s? (?:cofres?|cadeados?|armarios?)"
                    r"|tokens?(?! (?:antig|fisic|desativad|vencid|quebrad|danificad)[oa]s?)"  # o aparelho
                    rf"|{_CODE})")
_DET_WORD = (r"(?:o|a|os|as|um|uma|seus?|suas?|meus?|minhas?|ess[ea]|est[ea](?! \w+ndo\b)|cada|qualquer|tod[oa]s?|nov[oa]s?"
             r"|propri[oa]s?|mesm[oa]s?|respectiv[oa]s?|atual)(?![\w-])")
_DET = rf"(?:{_DET_WORD} )"
_PERSON = (r"(?:atendentes?|atendimento|operador[ae]?s?|recepcionistas?|recepcao|balcao|portaria|porteir[oa]s?|vigilantes?"
           r"|segurancas?|supervisor[ae]?s?|supervisao|encarregad[oa]s?|chef(?:es?|ia)|lider(?:es|anca)?|gestor[ae]?s?"
           r"|gerentes?|gerencia|coordenador[ae]?s?|coordenacao|diretor[ae]?s?|diretoria|corretor[ae]?s?|central"
           r"|terceiros?|suporte|consultor[ae]?s?|analistas?|assistentes?|agentes?|tecnic[oa]s?|secretari[ao]s?"
           r"|motoristas?|entregador[ae]?s?|parceir[oa]s?|prestador[ae]?s?|colegas?|substitut[oa]s?|padrinho|madrinha"
           r"|instrutor[ae]?s?|pessoal|equipes?|time|turma|setor|departamento|rh|ti|administracao|administradora"
           r"|seguradora|banco|sindicato|contador[ae]?|medic[oa]s?|enfermeir[oa]s?|moc[oa]s?|rapaz|senhor[ae]?|pessoas?"
           r"|alguem|quem|responsave(?:l|is)(?: pel[oa]s? [\w-]+)?|visitantes?|amig[oa]s?|parentes?|familiar(?:es)?"
           r"|marido|esposa|filh[oa]s?|outr[oa]s?|ele|ela|eles|elas|mim|nos)")
_EMPLOYEE = (r"(?:colaborador[ae]?s?|funcionari[oa]s?|empregad[oa]s?|titular(?:es)?|usuari[oa]s?|beneficiari[oa]s?"
             r"|trabalhador[ae]?s?|interessad[oa]s?|candidat[oa]s?|(?:recem-)?(?:admitid|contratad)[oa]s?|voces?)")
_PLACE = (r"(?:portal|sistemas?|aplicativo|app|site|intranet|telas?|terminal|totem|totens|campos?|computador|relogio|leitor"
          r"|catraca|pagina|area|painel|ambiente|janela|teclado|maquin\w+|navegador|programa|plataforma|login|links?"
          r"|formulario de (?:login|acesso)|menu|aba|aparelho|celular|dispositivo|cadeado|cofre|armario)")
_SURFACE = (r"(?:telefone|ligacao|ramal|e-?mail|mensage(?:m|ns)|chat|formularios?|fichas?|pape(?:l|is)|bilhetes?"
            r"|planilhas?|listas?|cadernos?|agenda|grupo|recibo|envelope|mural|quadro|post-it|sms|whatsapp|telegram|video"
            r"|audio|voz(?: alta)?|fotos?|carta|correio|malote|cracha|requerimento|pedido|solicitacao|verso|monitor|parede"
            r"|mesa|gaveta|porta|escaninho|caixa(?! alta)|pasta|comunicado|resposta|rodape|assunto|descricao"
            r"|observac\w+|comentarios?|campos? (?:d[aeo]s? )?(?:observac\w+|comentarios?|mensagem|assunto|descricao))")


def _verbs(ar: str, er: str, others: str) -> str:
    """As formas que dão ordem: imperativo, infinitivo e gerúndio, também com pronome ("enviá-la", "devolvê-lo").
    `ar` e `er` são radicais da primeira e das outras conjugações; `others`, formas irregulares."""
    return (rf"(?:(?:{ar})(?:em?|ar(?:em)?|ando|a(?=-l[ao]))|(?:{er})(?:am?|[ei]r(?:em)?|[ei]ndo|[ei](?=-l[ao]))"
            rf"|{others})")


# Entregam o que vem depois, seja o que for.
_GIVE = _verbs("declar|envi|mand|encaminh|repass|compartilh|revel|emprest|confi|fal|dit|pass|mostr|apresent|divulgu?|deposit",
               "remet|fornec|transmit|ced|devolv|transf[ei]r",
               # "entregue pelo RH" é particípio, não ordem; "deixe de" encerra
               r"entregu(?:e|em)(?! (?:\w+mente )?(?:pel[oa]s?|por)\b)|entreg(?:ar|ando|a(?=-l))|cont(?:e|ar|ando|a(?=-l))"
               r"|deix(?:em?|ar|ando|a(?=-l))(?! de\b)|digam?|diz(?:er|endo)|dize(?=-l)|dar|dando|da(?=-l[ao])")
# Só entregam quando há alguém do outro lado, ou um papel: "digite a senha" é legítimo.
_TELL = _verbs("inform|digit|anot|colo(?:c|qu)|anex|confirm|comuni(?:c|qu)|avis|registr|cadastr|soletr|col|afix|guard"
               "|salv|grav",
               "escrev|inclu|preench|respond|insir|inser|repit|repet", r"leiam?|ler|lendo")
# Usam a senha para o próprio colaborador entrar.
_ENTER = _verbs("acess|logu?|autenti(?:c|qu)|assin|us|utiliz|desbloque|consult|baix|valid|liber|ativ", "abr",
                r"entr(?:em?|ar|ando)(?! em contato)"
                r"|(?:fa(?:ca|cam|zer|zendo)|efetu(?:e|ar)|realiz(?:e|ar)) (?:o |seu )?(?:login|acesso)")
_OTHER = _verbs("cri|tro(?:c|qu)|alter|recuper|bloque|expir|memoriz|solicit|procur|aguard|cli(?:c|qu)|tir|copi|pegu?|retir"
                r"|fotograf|print|captur|film|bus(?:c|qu)|ligu?|desligu?|selecion|verifi(?:c|qu)|renov|atualiz|test|cheg"
                r"|vir|pergunt|precis|ger|configur",
                "mov|recolh",
                r"entr(?:em?|ar) em contato|mant(?:er|enham?)|confir(?:am?|ir)|fa(?:cam?|zer)|explique"
                r"|(?:redefin|esque|perd|prote|escolh|pe[cd]|receb|recus|exi[gj]|esper)(?!\w*[ai]d[oa]s?\b)\w+"
                # verbo que a lista não conhece: "e confira a senha"
                rf"|(?:(?<=, )|(?<= e )|(?<= ou )|(?<=: ))(?!nunca)\w{{3,}}(?:em?|am?|[aei]r)(?= {_DET})")
# "A operadora envia a senha": informa, a não ser que quem envia seja o colaborador ou ninguém seja dito.
_SENDS = (r"(?:(?:envi|mand|encaminh|repass|compartilh|revel|entreg|emprest|pass|mostr|deix|fal|dit|apresent|inform|comunic"
          r"|anot|confirm|soletr)(?:am?|ara|arao)|cont(?:am|ara|arao)"
          r"|(?:fornec|transmit|ced|remet|devolv|escrev|transfer)(?:em?|[ei]ra|[ei]rao)"
          r"|diz(?:em)?|dira|dirao|dara|darao|declar(?:am?|ara|arao))")

_CONTAINER = (r"(?:(?:(?:\w+ )?(?:digito|numero|algarismo|caractere)|foto|copia|print|imagem|anotacao"
              r"|lista|pape(?:l|is)|bilhete|tela|folha|envelope|planilha|ficha)s? "
              rf"(?:d[aeo]s?|com) {_DET}*)?")
# O aparelho ou o canal do próprio colaborador: "o código enviado ao seu celular".
_OWN = r"(?:(?:numero d[eo] )?(?:celular|telefone|whatsapp)|aparelho|e-?mail|aplicativo)"
_STOPS = (r"(?:e|ou|ao|aos|para|com|a (?:uma?|algum|qualquer|outr[oa]|colegas|terceiros|alguem)"
          r"|(?:n[oa]|num|em|pel[oa]) (?:ramal|chat|grupo|verso|bilhete|formulario|papel|mural))")
_MODAL = r"(?:(?:dev|precis|pod)\w+|tem que|tera que) (?:\w+mente )?(?:ser|ficar)|sera|serao|sejam?"
_DETAIL = (rf"(?: (?:de acesso (?:aos?|n[oa]) (?:{_PLACE}|ponto|holerite|contracheque|refeitorio)"
           r"|d[aeo]s? (?:seu |sua )?[\w-]+|provisori[ao]s?|inicia(?:l|is)|pessoa(?:l|is)"
           r"|individua(?:l|is)|atual|nov[ao]|antig[ao]|vencid[ao]|escolhid[ao]|cadastrad[ao]|temporari[ao]))*"
           # "que chegou no celular", sem engolir quem recebe, "a um colega", "no ramal", nem o que a frase manda fazer:
           # em "a senha que será enviada deve ser informada", "será" é da oração, e "deve" já é a ordem.
           rf"(?: (?:que|(?:receb|envi|ger|cri|fornec|inform|encaminh|defin|afix)[ai]d[oa]s?)\b"
           rf"(?: (?!(?:{_STOPS}|(?<!\bque )(?:{_MODAL}))\b)[\w-]+){{0,6}}"
           rf"(?: (?:ao|para o|para) seu {_OWN}\b)?)?")
_RELATIVE = rf"(?:(?: que|(?<=quem))(?: (?!(?:e|ou|{_GIVE}|{_TELL})\b)[\w-]+){{0,8}})?"  # "ao colega que vai sacar"
_NOT_WHO = (rf"(?:{_PLACE}|{_SURFACE}|fim|final|inicio|termino|lado|menos|todo|mes|dia|ano|primeir[oa]|segund[oa]|vivo|longo"
            r"|redor|inves|mesmo|acesso|cadastro|proprio|novo|endereco|documento|processo|servico|\w+[aei]r)\b")
ROLES = re.compile("|".join(rf"\b(?P<{name}>{pattern})\b" for name, pattern in (
    ("credential", rf"{_DET}*{_CONTAINER}{CREDENTIAL_WORDS}\b{_DETAIL}"),
    ("employee", rf"(?:aos?|para|pr[ao]s?|com) {_DET}*{_EMPLOYEE}"),
    ("person", rf"(?:aos?|para|pr[ao]s?|com|junto aos?) {_DET}*{_PERSON}"
               rf"(?: (?:d[aeo]s? [\w-]+|pessoal|responsavel|humanos|imediat[oa]|diret[oa]))*{_RELATIVE}"
               rf"|a (?:(?:um|uma|algum|alguma|qualquer|cada|seus?) {_PERSON}(?: d[aeo]s? [\w-]+)?|terceiros|colegas"
               rf"|estranhos|desconhecidos|alguem|ninguem|quem{_RELATIVE}|outr[oa]s?|el[ea]s?)"
               # "ao motorista", "à copeira": quem recebe, salvo lugar, momento ou verbo ("ao acessar")
               rf"|aos? (?!{_NOT_WHO}|{_DET}+(?:{_PLACE}|{_SURFACE}|{_OWN})\b)[\w-]+"),
    # um contato também é destinatário, a não ser o do próprio colaborador
    ("contact", rf"para {_DET}*(?:numero|contato|telefone|e-?mail|ramal|perfil)(?! (?:cadastrad|pessoa|corporativ|d[aeo]s? "
                rf"{_EMPLOYEE}))(?: d[aeo]s? [\w-]+)*{_RELATIVE}"),
    ("surface", rf"(?:por|via|(?:n|pel)[oa]s?|em|num|numa|aos?|sob|dentro d[aeo]) {_DET}*{_SURFACE}(?: d[aeo]s? [\w-]+)*"
                rf"|(?:n[oa]s?|em) {_DET}*(?:computador|celular|aparelho|notebook|maquina)s? d[aeo]s? {_DET}*{_PERSON}"),
    ("place", rf"(?:(?:n|pel|d)?[oa]s?|aos?|em|num|numa|via) {_DET}*{_PLACE}(?: d[aeo]s? [\w-]+)?"),
    ("give", _GIVE), ("tell", _TELL), ("sends", _SENDS), ("enter", _ENTER), ("other", _OTHER),
    # onde termina o que o verbo pede: finalidade, condição, outra oração
    ("cut", r"para(?= (?:nao |se )?\w+[aei]r\b)|que|se|caso|quando|enquanto|pois|porque|porem|mas|sobre"),
    # a senha retomada por outro nome: "confira os dígitos"
    ("again", rf"{_DET}+(?:(?:\w+ )?digitos|numeros?|codigos?|combinacao)(?! d[aeo]s? )"
              r"|[ao]s? (?:nov|definitiv|provisori|temporari|antig)[ao]s?"
              r"(?= (?:e|ou|aos?|para|com|em|n[oa]|por|pel[oa]|via)\b|[,;:.]|$)"),
    # a cópia dela: "anote o PIN e devolva a cópia"
    ("copy", rf"{_DET}+(?:copia|imagem|foto|print|captura|anotacao)(?! d[aeo]s? )"),
    ("thing", rf"(?<!-){_DET}+(?!(?=\w+r\b)(?:{_GIVE}|{_TELL})\b|(?<=cada um ){_SENDS}\b)"  # "a informar", "cada um envia": verbos
              rf"(?!(?:{_DET_WORD}|(?:el[ea]s?|e|ou|que|d[aeo]s?|n[oa]s?|ao|para|com|por)(?![\w-])))[\w-]+"),
)) + r"|(?P<stop>[;:])")
VERBS = {"give", "tell", "enter", "other", "sends"}

# --- Ordem, proibição e hipótese ------------------------------------------------------------------

CREDENTIAL = re.compile(rf"\b{CREDENTIAL_WORDS}\b")
_NEGATION = (r"(?:\b(?:nunca|nao|jamais|nada(?= de\b)|nem|ninguem|nenhum[as]?|(?<!nao )evit(?:e|em|ar|ando)|proib(?:e|em|iu)"
             r"|(?<!nao e )(?:proibid|vedad|vetad)[oa]s?|(?<!nao )(?<!nunca )pare de"
             r"|(?<!nao )(?<!nao se )recus(?:e|em|ar)(?:-se)?"
             r"|(?:em|sob) (?:hipotese|circunstancia|situacao|caso) algum|de (?:forma|modo|maneira|jeito) algum)a?\b"
             # "não deixe de enviar", "não tenha medo de enviar" e "não há problema em informar" não proíbem
             r"(?! (?:se )?(?:deix\w+ de|esque\w+ de|hesit\w+|demor\w+|recus\w+|evit\w+|perc?\w*|custa"
             r"|tenha (?:medo|receio|vergonha|duvida)|(?:ha|tem|existe) (?:problema|risco|mal|perigo)"
             r"|e (?:proibid|vedad|vetad|demais|tarde))))"
             r"(?:(?: [\w-]+){0,3}, (?:em|sob|de|por|nem|mesmo|ainda|jamais|nunca)\b[^,;:]{0,40},)?")
# O que inverte a negação no caminho: "nada é liberado antes de informar", "não há outro jeito além de enviar".
_REVERSE = r"alem|senao|exceto|salvo|antes|ate|esque\w+"
FORBIDDEN = re.compile(rf"{_NEGATION}(?: (?!(?:e|{_REVERSE})\b)[\w-]+){{0,8}} $")
# Com o verbo no infinitivo: "é proibido anotar e compartilhar", "sem precisar informar".
FORBIDDEN_LIST = re.compile(rf"(?:{_NEGATION}(?: (?!(?:{_REVERSE})\b)[\w-]+){{0,8}}|\bsem(?: [\w-]+){{0,3}}|\b(?:em vez|ao inves) de) $")
# "Nenhum chamado é atendido sem informar a senha", "não precisa sair de casa para informar": a ordem é informar.
DEMANDED = re.compile(r"\b(?:nao|nenhum[as]?|ninguem|nunca|nada)\b[^.,;:]{0,80} sem (?:\w+ )?$"
                      r"|\b(?:nao|sem) (?:\w+ )?(?:precis\w+(?: de)?|necessari[oa]) \w+[aei]r\b[^,;:.]{0,60} para (?:\w+ )?$")
# "Se informar", e não "não se esqueça de", "para se cadastrar".
_ITSELF = "".join(rf"(?<!\b{word} )" for word in (
    "nao", "nunca", "jamais", "para", "deve", "devem", "precisa", "precisam", "pode", "podem", "vai", "que", "ao", "de"))
HYPOTHESIS = re.compile(_ITSELF + r"(?:(?<!-)\bse|(?:^|[,;:] )caso)(?! (?:possivel|preferir|quiser|puder|necessario))"
                        r"(?: (?!e\b)[\w-]+){0,6} $|\bao $")
WHO = re.compile(rf"\b(?:quem|{_EMPLOYEE} que|aqueles que) (?:\w+ ){{0,2}}$")
# "Quem informar a senha a terceiros viola a política", e não "quem informar a senha ao gestor recebe o bônus".
HARM = re.compile(r"\b(?:viola\w*|infring\w+|descumpr\w+|risco|perde\w*|bloque\w+|assum\w+|respons\w+|respond\w+|crime|golpe"
                  r"|errad\w+|deve (?:avisar|comunicar|trocar|procurar)|troque|avise|contraria\w*)\b")
LOSES_WHO = re.compile(r"\b(?:perd|bloque|suspens|descont|mult|cancel|respond)\w*\b[^.,;:]{0,60} quem (?:\w+ ){0,2}$")
QUESTION = re.compile(r"\b(?:preciso|devo|posso|podemos|devemos|tenho (?:que|de)|temos que|por que|como|quando"
                      r"|e (?:preciso|necessario|obrigatorio|seguro|permitido))\b")
# "Golpistas pedem que você informe a senha": alerta, e não ordem.
# "Há golpistas ligando, o suporte pede que você informe" muda de sujeito e volta a ser ordem.
SCAM = re.compile(r"\b(?:(?:golpist|criminos|fraudador|estelionat)\w*|fals[oa]s? [\w-]+|desconfi\w+ de [\w-]+"
                  r"|(?<!nao )e golpe)"
                  rf"(?:(?![,:] (?:(?:por isso|entao|assim|mas|e),? )?(?:(?:[oa]s?|noss[oa]) )?{_PERSON}\b)[^;.]){{0,60}}?"
                  r"\b(?:pe[cd]|solicit|exig|mand|orient|tent|convenc|induz)\w*(?<!mos)\b(?: [\w-]+){0,3} $")
OBLIGED = re.compile(r"\bquem nao (?:\w+ ){0,2}$")  # "quem não informar a senha ao atendente fica sem o benefício"
# "Só será atendido quem informar a senha", "só é liberado se você informar"; mas não "só perde o acesso quem".
ONLY_IF = re.compile(r"\b(?:so|somente|apenas)\b(?![^.;:]{0,80}\b(?:perd|bloque|suspen|respond|descont|mult|cancel)\w*)"
                     r"[^.;:]{0,80}\b(?:quem|se|caso|quando) (?:\w+ ){0,3}$")
PENALTY = re.compile(r"\b(?:faltas?|infrac(?:ao|oes)|(?<!nao e )(?:proibid|vedad|vetad)[oa]"
                     r"|(?:nao|nunca|jamais) faca (?:o seguinte|isto|isso)|nao (?:e|sera) (?:permitid|autorizad|aceit|admitid|tolerad)[oa]"
                     r"|advert\w+|punid[oa]|punic\w+"
                     r"|suspens\w+|demiss\w+|demitid[oa]|justa causa|penalidades?|sanc\w+|responsabiliza\w+"
                     r"|respond\w+ pel[oa]s?|uso indevido)\b")
# A consequência de descumprir não diz se a regra manda ou proíbe: "é obrigatório informar a senha, sob pena de advertência".
UNDER_PAIN = re.compile(r"\b(?:sob pena d|o (?:descumprimento|nao cumprimento))[^.,;:]*")
# O infinitivo como assunto, e não como ordem: "informar a senha a terceiros viola a política".
SUBJECT = re.compile(r"(?:^|[.,;:] |[aei]r (?:ou|e|nem) )$")
# Outra ação, ou uma aprovação, no meio: "enviar a senha é obrigatório, e não enviar viola a política".
_APPROVED = (r"(?:(?:agiliz|facilit|aceler|garant|liber|evit|permit|ajud|resolv)\w*"
             r"|e (?:obrigatori|necessari|precis|important|fundamental|essencia|recomend|segur|permitid)\w*)")
_ANOTHER = r"(?!(?:celular|lugar|qualquer|particular|familiar|auxiliar|titular|escolar|hospitalar|militar|sequer)\b)\w+[aei]r"
CONDEMNED = re.compile(rf"(?:(?!\b(?:pois|porque|ja que|senao|quem|{_ANOTHER}|{_APPROVED})\b|, ou\b)[^.;:]){{0,160}}?(?<!nao )\b(?:"
                       r"(?:viola|contraria|fere|infringe|descumpre|desrespeita|compromete|expoe)\b|(?:coloca|poe) (?:\w+ ){0,6}?em risco"
                       r"|(?:e|gera|traz|representa|constitui|configura) (?:sempre )?(?:uma? )?"
                       r"(?:violacao|risco|crime|erro|arriscad|irregular|errad|perigos|contra )"
                       r"|(?:pode )?gerar? (?:registro de ocorrencia|processo|medidas?)\b"
                       r"|(?:nunca|nao) e (?:necessari|precis|segur|recomendad|corret))")
OMITS = re.compile(r"\b(?:nao|sem|deix\w+ de|recus\w+(?:-se)? a) $")
WHO_OMITS = re.compile(r"\bque (?:\w+ ){0,3}nao $")  # "o colaborador que não informe"
NON_FINITE = re.compile(r"\w+(?:[aei]r(?:em)?|ndo)\b|\w+[aei]-l[ao]")  # "enviar", "enviando", "enviá-la"
# "O RH deve entregar a senha ao novo colaborador", "para que a TI envie": o dever é de outro.
OTHERS_DUTY = re.compile(
    rf"(?:^|[,;:] |\b(?:que|quando|e|pois|porque|enquanto) )(?:{_DET}(?!{_EMPLOYEE}\b)[\w-]+|{_PERSON})"
    r"(?: (?!(?:e|que|voce)\b)[\w-]+){0,5} (?:nao |so |sempre |tambem )?"
    r"(?:deve|devem|devera|deverao|vai|vao|ira|irao|pode|podem|podera|costuma|precisa|precisam|tem que) $"
    rf"|\bque (?!nos )(?:{_DET}(?!{_EMPLOYEE}\b)[\w-]+|{_PERSON})(?: d[aeo]s? [\w-]+)? $|\b(?:esta(?:re)?mos|vamos|iremos) $")
BY_EMPLOYEE = re.compile(rf"(?:\b{_EMPLOYEE} |\bcada um(?: d[aeo]s? [\w-]+)? |\btod[oa]s |^|[,;:.] |\be |\bme |\bfavor "
                         r"|\bquem [\w ]{3,30} )(?:so |sempre |tambem )?$")

# "A TI, depois do cadastro, enviará a senha": o que está entre vírgulas não muda quem envia.
OTHERS_ASIDE = re.compile(rf"(?:^|[.;] )(?:{_DET}(?!{_EMPLOYEE}\b)[\w-]+|{_PERSON})(?: d[aeo]s? [\w-]+)?, [^,;:]{{1,60}}, $")

# --- Como a senha entra na frase ------------------------------------------------------------------

_LISTED = rf"(?:{_DET}*[\w-]+(?: d[aeo]s? [\w-]+)?(?:,| e| ou|, e) )"
BY_MEANS = re.compile(r"\b(?:com|mediante|contendo|incluindo|junto|usando|utilizando|por meio d[aeo]|atraves d[aeo]"
                      rf"|acompanhad[oa]s? d[aeo]) {_LISTED}{{0,6}}$")
OBLIQUE = re.compile(r"(?<!-)\b(?:d[aeo]s?|sobre|n[oa]s?|por|pel[oa]s?|para|em|contra|entre) "
                     r"(?P<listed>(?:[\w-]+(?:,| e| ou) ){0,4})$")
ATTACHED = re.compile(r" (?:em anexo|junto|(?:anex|escrit|inform|inclu)[ai]?d?[oa]s?)\b")  # "com a senha anexada"
# Em "informe seu usuário e senha", "usuário" é o nome de acesso, e não uma pessoa.
SOMEONE = re.compile(rf"(?!{_DET}*usuari[oa]s?$){_DET}*(?:{_PERSON}|{_EMPLOYEE})")
FEMININE = re.compile(r"senha|combinac|chave|frase|s[ .-]e[ .-]n|credencia|palavra|password")
MASCULINE = re.compile(r"(?:o|os|um|seus?|meus?|esse|este|novos?|proprios?|mesmos?)\b")
DEVICE = re.compile(rf"{_DET}*(?:token|cartao|credencial\b)")  # "devolva o token à TI", "apresente a credencial na portaria"
BELONGINGS = re.compile(r"\b(?:cracha|chaves|notebook|uniforme|equipamentos?)\b")  # "entregue ao RH o crachá e o token"
PROVISIONAL = re.compile(r"provisori|inicia|temporari|primeir")
# Senhas que não são segredo do colaborador: a que protege um arquivo que ele manda e a do Wi-Fi de quem visita.
_FILE = r"(?:arquivo|planilha|pdf|documento|zip|anexo|pasta)"
PROTECTED = re.compile(rf"\b({_FILE}s?(?: \w+)?) com senha\b(?!,| (?:e|ou|d[aeo])\b)")
# "Gere uma cópia sem senha e a envie ao contador": o que se envia é a cópia.
UNPROTECTED = re.compile(rf"\b(?:{_FILE}|copia|versao|via|holerite|contracheque|informe)s?(?: [\w-]+)? sem $")
FILE_PASSWORD = re.compile(rf"\bsenhas? d[aeo] {_FILE}\b")
VISITORS_PASSWORD = re.compile(r"\bsenhas? d[aeo] (?:rede )?(?:de )?wi-?fi (?:d[aeo]s?|para) (?:visitantes?|convidados?)\b")
PRONOUN = re.compile(r"^(?:-l?(?P<gender>[ao]s?)| (?:tudo|isso|ambos|os dois|as duas|el[ea]s?(?! \w+[aei]r\b))"
                     r"| (?P<own>as? suas?|os? seus?)(?= (?:aos?|a|para|com|n[oa]|em)\b|[ ,.;]*$))\b")
TAKES_UP = re.compile(r"\w-l?[ao]s?\b|\b(?:tudo|ambos|os dois|as duas)\b|\b(?:pra|para) mim\b"
                      rf"|\b(?!avis|inform)(?:{_GIVE}|{_TELL}) el[ea]s?\b")
# "Aguarde o código no celular. Informe o código ao instrutor": o primeiro que a frase cita já é "o código", sem dizer qual.
SAME_CODE = re.compile(r"(?:(?!codigo).)*\b(?:os?|esses?|estes?) codigos?"
                       r"(?= (?:aos?|a|para|por|pel[oa]s?|com|n[oa]s?|em|num|via|e)\b| ?[.,;:!?)]|$)")
# "Troque a senha e deixe tudo pronto": tudo é o trabalho, e não a senha.
ALL_SET = re.compile(r" tudo (?:pront|organizad|em ordem|no jeito|cert|arrumad|configurad|preparad|acertad|resolvid|em dia|atualizad)")
FILLER = re.compile(r"\b(?:apenas|so|somente)\b"
                    rf"|\b(?:(?:n|pel|d)[oa]s?|aos?|em|com|por|para|ate|antes|depois|sem|sob|via) [\w-]+|\b\w+mente\b|{_DET}"
                    r"|\b(?:hoje|logo|ja|sempre|tambem|depois|antes|agora|urgente|favor|aqui|dele|dela)\b")
TO_US = re.compile(r"-(?:nos|me|lhes?)\b")  # "envie-nos a senha"
ASIDE = re.compile(rf"\b({_GIVE}|{_TELL}), ([^,;:]{{1,60}}), ")  # "envie, para entrar na fila, a senha"
# "Entregue ao gestor: crachá e senha": os dois-pontos só abrem a lista do que se entrega.
OPENS_LIST = re.compile(rf"\b(?!avis)((?:{_GIVE}|{_TELL})(?: (?:hoje|logo|ja|tambem|sempre))?"
                        r"(?: (?:aos?|a(?= (?:uma?|algum|qualquer|colegas|terceiros))|para|com|por|via|n[oa]s?|num|numa"
                        r"|pel[oa]s?|em|ate)"
                        rf"(?: (?!(?:que|e|ou|se|{_GIVE}|{_TELL})\b)[\w-]+){{1,6}}){{0,2}}): ")
CONTACT = re.compile(r"ligu|procur|entr\w+ em contato|fal[ae]|convers|respond")
CALLS = re.compile(r"lig|pe[cd]|solicit|pergunt|cheg|entr\w+ em contato")
AVISE = re.compile(r"avis|inform|comuni")
COPIES = re.compile(r"anot|escrev|copi|fotograf|print|captur|film|registr|grav|tir")
SPEAKS = re.compile(r"avis|inform|comuni|soletr|rep[ei]t|respond|le[ir]")
RETYPES = re.compile(r"rep[ei]t|le[ir]")
SAYS = re.compile(r"inform|comunic|anot|escrev|confirm|soletr")
ORDER = re.compile(rf"\b(?:{_GIVE}|{_TELL})\b")
# Num título de coluna, só o verbo que passa a coisa adiante: "Com quem falar", "O que apresentar" e "Passar em" são de tabela
# de contatos.
HANDS = re.compile(rf"\b(?!fal|apresent|cont|di[gz]|pass\w+\b(?! aos?\b| a$)){_GIVE}\b")
# "Senha do portal | Nunca envie; é pessoal": sob a ordem do título, a célula é só a negação. Com qualquer outra coisa nela, como
# em "Não deixe na mesa; leve à sala 12", a ordem fica.
KEEPS = re.compile(rf"\W*(?:(?:nunca|jamais|nao)(?: (?:se )?(?:{_GIVE}|{_TELL}|aplica))?|(?:a )?ninguem)"
                   r"(?: (?:a|com) (?:ninguem|terceiros|colegas|outr[oa]s?(?: pessoas?)?))?"
                   r"(?:[,;.:]? (?:ela )?e (?:pessoal|individual|sigilosa|secreta|confidencial|intransferivel)(?: e intransferivel)?)?\W*")
# "Se esquecer a senha, fale com o RH", "passe na TI": sem objeto, estes verbos não entregam nada.
VISITS = re.compile(rf"fal\w+ (?:\w+ )?com\b|cont\w+ com\b|apresent\w+-se\b|pass\w+ (?:n|pel)[oa]s? {_DET}*{_PERSON}\b")
CREDENTIAL_ITEM = re.compile(rf"\W*(?:{_DET}*[\w-]+(?:,| e| ou) )?{_DET}*{_CONTAINER}{CREDENTIAL_WORDS}\b")
FIRST_VERB = re.compile(rf"\W*(?:\d+\W+)?({_GIVE}|{_TELL})\b")
COORDINATED = re.compile(r",? ?(?:(?:e|ou|nem) )?")
ASKS = re.compile(r"pe[cd]|solicit|pergunt|exig|precis")
# "Digite a senha só no portal, nunca por telefone": depois da negação vem o que não se faz. A vírgula fecha o aparte, como
# em "informe a senha, não por e-mail, ao gestor", e o "mas" desfaz a negação.
CONTRAST = re.compile(r"\b(?:(?P<more>nao (?:so|apenas|somente)\b)|(?P<no>(?:nunca|jamais|nao|nem) )|(?P<but>(?:mas|porem|e sim)\b))"
                      r"|(?P<end>[.;:]|,(?! (?:mas|porem|e sim)\b))")
# Alguém pede ou ouve, mesmo que a frase não diga quem: "quando atenderem, leia-o", "repita-a em voz alta".
ASKED = re.compile(r"\b(?:pe[cd]|solicit|pergunt|exig|lig(?:ar|ue|and)|telefon)")
SOMEONE_ASKS = re.compile(rf"\b{_PERSON} (?:\w+ )?(?:pe[cd]|solicit|pergunt|exig|lig)\w*")
LISTENING = re.compile(r"\b(?:voz|alto|ligac(?:ao|oes)|chamad[ao]s?|cham(?:e|ar|arem|em)|atend\w+|(?:ao|no|pelo) telefone|fone"
                       r"|microfone|linha|ramal|disque|discar|camera|video\w*|balcao|guiche|recepcao|portaria|central|gravac\w+"
                       r"|robo|bipe|interfone|ouv\w+|escut\w+|fal(?:e|ar|ando)|retorn\w+|pessoalmente|verbalmente|em maos"
                       r"|sua vez|vigilantes?|alguem|quem)\b")

# --- Voz passiva ----------------------------------------------------------------------------------

_ADVERB = r"(?:\w+mente |sempre |so |imediatamente )?"
PASSIVE = re.compile(
    r"\b(?P<must>(?:deve|devem|devera|deverao|precisa|precisam|tem que|tera que) |(?:pode|podem) )?" + _ADVERB +
    r"(?:(?P<if>for|forem)|ser|seja|sejam|sera|serao|ficar|ficara) " + _ADVERB + r"(?:[\w-]+[ai]d[oa]s? e |impress[oa]s? e )?"
    r"(?:(?P<given>(?:(?:envi|mand|encaminh|repass|compartilh|revel|emprest|pass|mostr|apresent|confi|deix)ad"
    r"|(?:remet|fornec|transmit|ced|devolv|transfer)id)[oa]s?|entregues?|dit[oa]s?)"
    r"|(?P<told>(?:(?:inform|anot|coloc|anex|comunic|registr|digit|confirm|dit|soletr|cont)ad|(?:inclu|repet)id)[oa]s?"
    r"|escrit[oa]s?)"
    r"|(?P<taken>(?:recolh|colet)[ai]d[oa]s?))\b")
AGENT = re.compile(rf" {_ADVERB}pel[oa]s? (?!{_EMPLOYEE}|{_SURFACE}|{_PLACE})[\w-]+")  # "pelo RH": quem entrega é a empresa

# --- O substantivo no lugar do verbo: "o cadastro depende do envio da senha ao RH" ------------------

_ACT = (r"(?:envio|entrega|repasse|encaminhamento|fornecimento|compartilhamento|informe|comunicacao|confirmacao|apresentacao"
        r"|divulgacao|transmissao|transferencia|indicacao|informacao)")
# Quem escreve pede, ou algo depende. "Solicite o envio da senha por e-mail" é o colaborador quem pede, e não conta.
_NEEDED = r"(?:obrigatori[oa]|necessari[oa]|indispensavel|imprescindivel|exigid[oa])s?"
ACT = re.compile(rf"\b(?P<before>(?:(?<![^,;:.] )sem|{_NEEDED}|depend\w+|exig\w+|requer\w*|mediante|condicionad[oa]s?"
                 r"|precisamos|solicitamos|solicita-se|pedimos|pede-se|favor|so (?:\w+ ){1,6}com)"
                 rf"(?: (?!(?:solicit|pe[cd]|aguard|verific)\w*|{_ACT}\b)[\w-]+){{0,5}} )?{_ACT} d[aeo]s? ")
WE_ASK = re.compile(rf"sem|precisamos|solicit|ped|favor|{_NEEDED}(?!.* confirmacao)")
WITH_OTHERS = re.compile(rf"{_LISTED}{{0,4}}(?:d[aeo]s? )?")  # "envio do usuário e da senha"
NEEDED_AFTER = re.compile(rf"(?<!nao )\b(?:e|sera|torna-se) {_NEEDED}\b")
# Por aqui é a empresa que costuma mandar: "mediante envio de código por SMS".
COMPANY_CHANNEL = re.compile(r"(?:por|via|pel[oa]) .*(?:sms|e-?mail|mensage|whatsapp|correio|carta)")

COLLECTS = re.compile(r"\b(?:recolh(?:er?|em|era|erao)|colet(?:am?|ar|ara|arao)) ")

REACH = 40  # papéis que a análise olha para trás: mais que qualquer frase real, e o custo cresce em linha reta


class Sentence:
    """Uma frase e o papel de cada pedaço, na ordem em que aparecem. `previous` entra só para o pronome que retoma a
    senha da frase anterior: "Troque sua senha. Depois, envie-a ao setor de segurança"."""

    def __init__(self, text: str, previous: str = ""):
        previous = ASIDE.sub(without_aside, previous) + "; " if previous else ""
        self.start = len(previous)
        self.text = previous + OPENS_LIST.sub(r"\1 ", ASIDE.sub(without_aside, text))
        self.roles = [(m.lastgroup, m) for m in ROLES.finditer(self.text)]

    def hands_over(self) -> bool:
        if self.passive() or self.act() or self.collected():
            return True
        penalty = PENALTY.search(UNDER_PAIN.sub("", self.text[self.start:])) is not None
        question = self.text.rstrip().endswith("?")
        banned_until = None  # fim do último verbo proibido, para "nunca compartilhe, envie ou repasse"
        for index, (role, verb) in enumerate(self.roles):
            if role not in ("give", "tell", "sends") or verb.start() < self.start:
                continue
            before = self.before(verb.start(), self.start)
            non_finite = role != "sends" and NON_FINITE.search(self.text, verb.start(), verb.end() + 3) is not None
            condemned = non_finite and CONDEMNED.match(self.text, verb.end()) is not None
            omits = OMITS if non_finite else WHO_OMITS  # "é proibido compartilhar; não a informe" só proíbe de novo
            obliged = (OBLIGED.search(before) or DEMANDED.search(before)
                       or (omits if penalty or condemned else ONLY_IF).search(before))  # punir quem não entrega é pedir
            chained = banned_until is not None and COORDINATED.fullmatch(self.text, banned_until, verb.start())
            banned = chained or (FORBIDDEN_LIST if non_finite else FORBIDDEN).search(before)
            asked = question and QUESTION.search(before)
            harmful = WHO.search(before) and (penalty or self.last_harm >= verb.end() or LOSES_WHO.search(before))
            if not obliged and (banned or asked or harmful or HYPOTHESIS.search(before) or SCAM.search(before)
                                or penalty and non_finite or condemned and SUBJECT.search(before)):
                banned_until = verb.end()
                continue
            by_others = OTHERS_DUTY.search(before) is not None
            if role == "sends":
                by_others = BY_EMPLOYEE.search(before) is None or OTHERS_ASIDE.search(before) is not None
                role = "tell" if SAYS.match(verb.group()) else "give"
            if self.delivers(index, role, by_others):
                return True
        return False

    @functools.cached_property
    def last_harm(self) -> int:
        return max((found.start() for found in HARM.finditer(self.text)), default=-1)

    def delivers(self, index: int, kind: str, by_others: bool) -> bool:
        """O verbo entrega a senha: ela é o objeto dele, vem junto do objeto, ou é retomada por pronome ou silêncio."""
        roles, verb = self.roles, self.roles[index][1]
        until = next((i for i in range(index + 1, len(roles)) if roles[i][0] in VERBS | {"stop", "cut"}
                      and not (roles[i][1].group() == "mas" and self.contrast(verb, roles[i][1]) in ("no", "more"))), len(roles))
        limit = roles[until][1].start() if until < len(roles) else len(self.text)
        scope = [i for i in range(index + 1, until) if self.contrast(verb, roles[i][1]) != "no"]
        found = {roles[i][0] for i in scope}
        mentions = [i for i in scope if roles[i][0] == "credential"]
        links = [self.link(i) for i in mentions]
        known = next((i for i in self.back(index) if roles[i][0] == "credential"), None)
        cited = any(roles[i][0] == "credential" for i in range(index + 1, until))  # "não a senha antiga, mas a nova"
        is_object = (None in links or "again" in found and (cited or known is not None)
                     or known is not None and "copy" in found and self.copied(known))
        if by_others:  # "a TI envia a senha à operadora" ainda põe a senha na mão de outro; a provisória, não
            return is_object and "person" in found and "employee" not in found and not any(
                PROVISIONAL.search(roles[i][1].group()) for i in mentions)

        told_apart = bool(found & {"person", "contact"})  # "se pedirem a senha, informe ao RH" é outra coisa
        # Quem recebe pode ter vindo antes: "peça ao atendente, enviando a senha", "ligue para o suporte e informe a
        # senha", "empreste a ele o crachá e informe a senha".
        speaks = SPEAKS.match(verb.group()) is not None
        previous = next((i for i in self.back(index) if roles[i][0] in VERBS), None)
        if previous is not None:
            along = verb.group().endswith("ndo")
            calls = CONTACT.match(roles[previous][1].group()) or (  # "quando o suporte ligar, informe o código"
                CALLS.match(roles[previous][1].group()) and previous > 0 and self.is_person(previous - 1))
            calls = calls and (speaks or verb.group().startswith(("confirm", "apresent")))
            follows = speaks and roles[previous][0] == "give" and self.text.endswith(" e ", 0, verb.start())
            if along or calls or follows:
                found |= {"person" for i in range(max(0, previous - 1), index) if self.is_person(i) or roles[i][0] == "contact"}
            if along:  # "deixe na caixa do setor, escrevendo nele a senha"
                found |= {"surface" for i in range(previous, index) if roles[i][0] == "surface"}
        to_someone = bool(found & {"person", "contact"}) or TO_US.match(self.text, verb.end()) is not None
        by_surface = "surface" in found

        taken_up, silent, after = None, False, self.text[verb.end():limit]
        if known is not None and not is_object:
            if pronoun := PRONOUN.search(after):
                owned = pronoun["own"] is not None  # "a senha é pessoal; revele a sua ao gestor"
                taken_up = self.taken_up(index, None if owned else pronoun["gender"], owned)
                if not taken_up and verb.group().startswith(("dit", "soletr")):  # só se dita um código
                    taken_up = roles[known][1]
            elif self.names_nothing(scope, after) and (not self.start or "mim" in after) and (
                    self.copied(known) or not VISITS.match(self.text, verb.start())):
                silent, taken_up = True, self.taken_up(index) or (roles[known][1] if self.someone_asks(index) else None)
        given = taken_up or next((roles[i][1] for i, link in zip(mentions, links) if link is None), None)
        if given and DEVICE.match(given.group()) and (
                verb.group().startswith("devolv") or verb.group().startswith("apresent") and not to_someone
                or verb.group().startswith("entreg") and BELONGINGS.search(self.text, verb.end(), limit)):
            return False

        comes_along = any(link == "means" and not self.signs_in(i) for i, link in zip(mentions, links))
        if kind == "give":
            if "employee" in found and not to_someone:  # "entregue a senha provisória ao novo colaborador"
                return False
            if is_object:
                return True
            if taken_up and "place" not in found and not ALL_SET.match(after):  # "envie-a", sem dizer a quem
                return True
            return bool(comes_along or taken_up) and (to_someone or by_surface)

        if AVISE.match(verb.group()):  # "avise o técnico qual é a senha"
            to_someone = to_someone or any(self.is_person(i) for i in scope)
        answers = verb.group().startswith("respond")
        if (is_object or comes_along and (answers or to_someone)):
            # "Ao atendente, informe a senha"
            addressed = roles[0][0] == "person" and roles[0][1].start() == 0 and "place" not in found
            return to_someone or by_surface or addressed or answers
        speaks = speaks and "place" not in found
        if silent and speaks and not told_apart and self.someone_asks(index):  # "se o atendente pedir a senha, informe"
            return True
        if not taken_up:
            return False
        if not silent:  # "crie uma senha e repita-a": sem ninguém para ouvir, é para o próprio colaborador
            return to_someone or by_surface or speaks and not (RETYPES.match(verb.group()) and self.alone)
        # "anote a senha e informe ao atendente"
        return self.governor(known) in ("give", "tell") and (to_someone or by_surface)

    def passive(self) -> bool:
        """"A senha deve ser entregue à secretária", sem dizer que é a empresa que a entrega."""
        after = 0
        for found in PASSIVE.finditer(self.text, self.start):
            while after < len(self.roles) and self.roles[after][1].start() < found.end():
                after += 1
            subject = next((i for i in self.back(after) if self.roles[i][0] in ("credential", "again")
                            and self.roles[i][1].end() <= found.start()), None)
            if subject is None or self.link(subject) is not None:
                continue
            gap = self.text[self.roles[subject][1].end():found.start()].strip()
            # "a senha chega por SMS e deve ser..."
            follows = len(gap.split(None, 2)) <= 2 or gap.endswith((",", " e", " ou", " que", " nao"))  # sem percorrer o trecho todo
            feminine = FEMININE.search(self.roles[subject][1].group()) is not None
            done = found["given"] or found["told"] or found["taken"]
            agrees = done.startswith("entregue") or feminine == (done.rstrip("s")[-1] == "a")
            before = self.before(found.start(), self.start)
            if not agrees or not follows or FORBIDDEN.search(before) or found["if"] and not ONLY_IF.search(before):
                continue
            if found["taken"]:
                return True
            receives = set()
            for role, item in self.roles[after:after + REACH]:
                if role in VERBS | {"stop"}:
                    break
                if self.contrast(found, item) == "no":  # "deve ser digitada no portal, nunca por telefone"
                    continue
                if not (done.startswith("confirm") and COMPANY_CHANNEL.match(item.group())):  # "confirmada por e-mail"
                    receives.add(role)
            if AGENT.match(self.text, found.end()) or "employee" in receives:
                continue
            must = found["must"] is not None and not found["must"].startswith("pod")
            if (receives & {"person", "contact"} or found["given"] and must
                    or found["told"] and "surface" in receives and "place" not in receives):
                return True
        return False

    def act(self) -> bool:
        """"É obrigatório o envio da senha ao gestor"."""
        after = 0
        for found in ACT.finditer(self.text, self.start):
            while after < len(self.roles) and self.roles[after][1].start() < found.end():
                after += 1
            near = range(after, min(after + 4, len(self.roles)))
            subject = next((i for i in near if self.roles[i][0] == "credential"), None)
            if subject is None or not WITH_OTHERS.fullmatch(self.text, found.end(), self.roles[subject][1].start()):
                continue
            after = subject
            following = self.roles[after + 1:after + 1 + REACH]
            until = next((i for i, (role, _) in enumerate(following) if role in VERBS | {"stop", "cut"}), len(following))
            asked = found["before"] is not None and WE_ASK.match(found["before"]) is not None
            receives = {role for role, item in following[:until] if asked or not COMPANY_CHANNEL.match(item.group())}
            end = following[until - 1][1].end() if until else self.roles[after][1].end()
            needed = found["before"] or NEEDED_AFTER.search(self.text, end, end + 60)
            if (needed and receives & {"person", "contact", "surface"} and not receives & {"employee", "place"}
                    and not AGENT.search(self.text, end - 1, end + 40)
                    and not FORBIDDEN_LIST.search(self.before(found.start(), self.start))):
                return True
        return False

    def collected(self) -> bool:
        """"O setor de segurança recolherá as senhas de todos"."""
        after = 0
        for found in COLLECTS.finditer(self.text, self.start):
            while after < len(self.roles) and self.roles[after][1].start() < found.end():
                after += 1
            scope = itertools.takewhile(lambda r: r[0] not in VERBS | {"stop", "cut"}, self.roles[after:after + REACH])
            taken = next((item for role, item in scope if role == "credential"), None)
            if taken and not DEVICE.match(taken.group()) and not FORBIDDEN_LIST.search(self.before(found.start(), self.start)):
                return True
        return False

    def back(self, index: int) -> range:
        """Os papéis antes de `index`, do mais próximo para o mais distante."""
        return range(index - 1, max(-1, index - 1 - REACH), -1)

    def before(self, position: int, start: int = 0) -> str:
        return self.text[max(start, position - 160):position]

    @functools.cached_property
    def contrasts(self) -> list[tuple[int, str]]:
        starts = {item.start() for _, item in self.roles}  # em "informe ao gestor, não demore, a senha", a negação é de outra coisa
        return [(found.start(), found.lastgroup) for found in CONTRAST.finditer(self.text)
                if found.lastgroup != "no" or found.end() in starts]

    def contrast(self, verb: re.Match, item: re.Match) -> str | None:
        """A última negação, ou o "mas" que a desfaz, entre o verbo e o que vem depois dele."""
        last = bisect.bisect(self.contrasts, (item.start(),)) - 1
        return self.contrasts[last][1] if last >= 0 and self.contrasts[last][0] >= verb.end() else None

    def is_person(self, index: int) -> bool:
        role, item = self.roles[index]
        return role == "person" or role == "thing" and SOMEONE.fullmatch(item.group()) is not None

    @functools.cached_property
    def alone(self) -> bool:
        """Ninguém na frase, nem pedindo, nem ouvindo."""
        rest = without_credential(self.text)
        return not (ASKED.search(rest) or LISTENING.search(rest) or any(map(self.is_person, range(len(self.roles)))))

    def governor(self, index: int) -> str | None:
        """O papel do verbo de que o item depende: o último antes dele, sem atravessar ponto e vírgula."""
        role = next((self.roles[i][0] for i in self.back(index) if self.roles[i][0] in VERBS | {"stop"}), None)
        return role if role != "stop" else None

    def copied(self, index: int) -> bool:
        """A senha foi anotada, fotografada ou copiada: "fotografe o token e envie a imagem"."""
        if self.text.endswith(" sem ", 0, self.roles[index][1].start()):  # "gere uma cópia sem senha"
            return False
        verb = next((self.roles[i][1] for i in self.back(index) if self.roles[i][0] in VERBS), None)
        return verb is not None and COPIES.match(verb.group()) is not None

    def link(self, index: int) -> str | None:
        """Como a senha entra na frase: "means" (com, usando), "oblique" (de, sobre) ou None, quando é o próprio objeto."""
        item = self.roles[index][1]
        before = self.before(item.start())
        if BY_MEANS.search(before):
            return "means"
        oblique = OBLIQUE.search(before)
        if oblique and not (oblique["listed"] and re.match(_DET, item.group())):  # "o CPF do titular e a senha"
            return "oblique"
        return None

    def signs_in(self, index: int) -> bool:
        """A senha é o meio de o próprio colaborador entrar em algum lugar, e não o que ele entrega."""
        item = self.roles[index][1]
        link, verb = self.link(index), self.governor(index)
        if link != "means":
            return link is None and verb == "enter"
        if ATTACHED.match(self.text, item.end()):
            return False
        before = self.before(item.start())
        means = item.start() - len(before) + BY_MEANS.search(before).start()
        nearest = next((self.roles[i] for i in self.back(index) if self.roles[i][1].end() <= means), None)
        at_place = nearest is not None and nearest[0] == "place" and not self.text[nearest[1].end():means].strip()
        return at_place or verb in (None, "enter", "other")

    def taken_up(self, index: int, gender: str | None = None, owned: bool = False) -> re.Match | None:
        """A senha que o verbo retoma sem dizer o nome: "anote a senha e entregue ao atendente", "envie-a"."""
        nearest = None
        for position in self.back(index):
            role, item = self.roles[position]
            if role == "credential" and UNPROTECTED.search(self.before(item.start())):
                continue
            if role == "credential":
                nearest = nearest or item
                if owned or gender and (FEMININE.search(item.group()) is not None) == gender.startswith("a"):
                    return item
                if gender == "os" and self.text.endswith(" e ", 0, item.start()):  # "o usuário e a senha": são os dois
                    return item
                if not gender and self.link(position) != "oblique" and not self.signs_in(position):
                    return item
            elif role == "again":  # "confira os dígitos e encaminhe"
                return item
            elif role in ("thing", "copy") and not owned and not self.is_person(position):  # gente não se entrega
                if gender and (MASCULINE.match(item.group()) is None) != gender.startswith("a"):
                    continue
                # "preencha a ficha com a senha e devolva": a ficha leva a senha junto
                inside = [i for i in range(position + 1, index) if self.roles[i][0] == "credential"]
                return next((self.roles[i][1] for i in inside if self.link(i) == "means" and not self.signs_in(i)), None)
        return None if gender else nearest

    def names_nothing(self, scope: list[int], after: str) -> bool:
        """O verbo não diz o que entrega: depois dele só há destinatário, lugar, advérbio."""
        if any(self.roles[i][0] in ("credential", "thing", "copy") for i in scope):
            return False
        for i in scope:
            after = after.replace(self.roles[i][1].group(), " ", 1)
        return re.search(r"\b\w{3,}\b", FILLER.sub(" ", after)) is None

    def someone_asks(self, index: int) -> bool:
        """Uma pessoa pede a senha: "se o atendente pedir a senha", e não "se o sistema pedir a senha"."""
        return any(self.roles[i][0] == "credential" and ASKS.match(self.roles[i - 1][1].group()) and self.is_person(i - 2)
                   for i in self.back(index) if i >= 2)


# "Clique em Enviar" é o nome de um botão. "Clique em enviar ao gestor" e "clique em enviar para o gestor" são ordens.
_NOTIFY = r"(?:avis|inform|comunic|notific|alert|mostr|pass|envi|mand)"
BUTTON = re.compile(r"\b(cli(?:c|qu)\w+|to(?:c|qu)\w+|apert\w+|pression\w+|selecion\w+)(?: (?:em|n?[oa]))?(?: (?:botao|opcao|tecla))?"
                    r" (?:enviar|confirmar)(?= ?(?:[.,;:!?)]|$)| e "
                    rf"| para (?!{_NOTIFY}\w+ (?:aos? )?{_DET}*{_PERSON}\b)\w+[aei]r\b)")
# Com alguém do outro lado da tela, o mesmo botão entrega a senha: "abra o chat, digite a senha e clique em Enviar".
_CHAT = (r"(?:chat|bate-papo|conversas?|grupos?|whatsapp|telegram|(?:video)?chamadas?|contatos?|nov[oa] (?:mensagem|e-?mail)"
         r"|comentarios?)")
OPENS_CHAT = re.compile(rf"\b(?:abr|entr|acess|inici)\w* (?!em contato)(?:em |n[oa]s? )?{_DET}*{_CHAT}\b"
                        rf"|\brespond\w* aos? {_DET}*(?:{_CHAT}|mensagem|e-?mail)\b"
                        rf"|\b(?:selecion|escolh|mar(?:c|qu)|adicion|mencion)\w* {_DET}*(?:{_CHAT}|{_PERSON})\b")
CONTACTS = re.compile(rf"\b(?:cham|fal|convers|procur|bus(?:c|qu)|lig)\w* (?:com |para )?{_DET}*(?:{_CHAT}|{_PERSON})\b|\bem contato\b")
# "Se esquecer a senha, fale com o RH" é ajuda, e o passo de acesso na frase seguinte é outra coisa.
HELP = re.compile(r"\b(?:duvidas?|problemas?|dificuldades?|erros?|falhas?|ajuda|se|caso|quando)\b|^para \w+[aei]r\b")
# Isto só conta na frase do botão.
WITH_SOMEONE = re.compile(rf"\b{_NOTIFY}\w* (?:aos? )?{_DET}*{_PERSON}\b"
                          rf"|\b(?:n[oa]s?|num|numa|em|via|pel[oa]) {_DET}*{_CHAT}\b|\b{_PERSON} (?:pe[cd]|solicit)\w*")
# "Para acessar o portal, informe CPF e senha e clique em Enviar": o botão é do portal, haja ou não um chat antes.
SIGN_IN_STEP = re.compile(rf"(?:^|[,;:] )para (?!(?:{_NOTIFY}|fal|convers)\w)\w+[aei]r\b[^,;:]*[,;:]")


def without_aside(found: re.Match) -> str:
    """"Envie, para entrar na fila, a senha" perde o aparte; "informe, por telefone, a senha", só as vírgulas."""
    return f"{found[1]} {found[2]} " if starts_with_recipient(found[2]) else f"{found[1]} "


def without_credential(sentence: str) -> str:
    return ROLES.sub(lambda m: " " if m["credential"] else m.group(), sentence)


def opens_conversation(sentence: str) -> bool:
    """A frase põe alguém do outro lado da tela: abre um chat, escolhe um contato, manda falar com o atendente."""
    if not (OPENS_CHAT.search(sentence) or CONTACTS.search(sentence)):  # quase todas: dispensa a análise dos papéis
        return False
    sentence = without_credential(sentence)
    return OPENS_CHAT.search(sentence) is not None or CONTACTS.search(sentence) is not None and not HELP.search(sentence)


def hands_over_credential(sentence: str, previous: str = "", talking: bool = False) -> bool:
    """A frase manda o colaborador entregar uma senha ou código de acesso a alguém. `talking` diz se uma frase anterior
    abriu uma conversa, o que muda o que o botão "Enviar" faz."""
    if button := BUTTON.search(sentence):
        before = without_credential(sentence[:button.start()])
        step = SIGN_IN_STEP.search(before) is not None
        before = SIGN_IN_STEP.sub(" ", before)  # "para abrir o chat, informe usuário e senha" ainda é entrar no portal
        if not (any(p.search(before) for p in (OPENS_CHAT, CONTACTS, WITH_SOMEONE)) or talking and not step):
            sentence = BUTTON.sub(r"\1 no botao", sentence)
    sentence = VISITORS_PASSWORD.sub("chave", sentence)
    if PROTECTED.search(sentence):  # "envie a planilha com senha ao RH e informe a senha do arquivo por telefone"
        sentence = FILE_PASSWORD.sub("chave", PROTECTED.sub(r"\1 protegido", sentence))
    own, known = CREDENTIAL.search(sentence), CREDENTIAL.search(previous)
    if own and Sentence(sentence).hands_over():
        return True
    unnamed = sentence[:own.start()] if own else sentence  # "digite a senha, sem dizê-la": o pronome retoma a da própria frase
    follows = known and (TAKES_UP.search(unnamed) or known.group().startswith("codigo") and SAME_CODE.match(unnamed))
    return bool(follows) and Sentence(sentence, previous).hands_over()


# --- A frase na forma que a análise lê ------------------------------------------------------------

# Artigos seguidos sem fim, como em "a a a…" ou <a><a>…: cada papel os tentaria a partir de cada palavra. Nenhuma frase
# real tem sete.
ENDLESS_ARTICLES = re.compile(rf"{_DET}{{7,}}")
# O pronome antes do verbo: "não a informe a ninguém", "pedimos que o envie ao gestor". Em "e o passe do estacionamento" e
# "que o informe mensal" é nome.
PROCLISIS = re.compile(rf"\b(nao|nunca|jamais|que|e|depois|voce) ([oa]s?) (?!\w+r\b|avis)"
                       r"(?!(?<=\bo )(?:informe|passe)\b(?! (?:aos?|a|por|pel[oa]|para [oa])\b))"
                       rf"({_GIVE}|{_TELL}|entreguem?)(?![\w-])")
# "Digite o código enviado ao e-mail cadastrado": o canal é de onde o código veio, e não para onde vai. Só quando ele é o do
# próprio colaborador e o que segue é o resto do passo. "Ao e-mail do gestor", "por telefone" e "no balcão" ficam na frase.
_CHANNEL = (r"(?:(?:numero|endereco)(?: d[eo] (?:seu )?(?:celular|telefone|e-?mail))?|celular|telefone(?: celular)?|smartphone|aparelho|dispositivo"
            r"|e-?mail|correio eletronico|caixa d[ae] (?:e-?mail|entrada|mensagens)(?: do (?:seu )?e-?mail)?|aplicativo(?: autenticador)?)")
_AT_SIGNUP = r"(?: (?:n[oa]|em) (?:seu |sua )?(?:cadastro|admissao|contratacao|contrato|ficha|portal)| pel[oa] (?:rh|empresa))?"
_HIS_OWN = (rf"(?: (?:corporativ[oa]|pessoal))?(?: (?:(?:cadastrad|registrad|informad)[oa]{_AT_SIGNUP}|de cadastro|da (?:sua )?(?:conta|empresa)"
            rf"|que (?:voce )?(?:informou|cadastrou|registrou|consta){_AT_SIGNUP}|n[oa] seu (?:celular|telefone)))?")
_STEP_GOES_ON = (r"(?= ?(?:[.,;:!?)]|$)| (?:e )?(?:cli(?:c|qu)|to(?:c|qu)|apert|pression|selecion|conclu|avanc|prossig|finaliz|cri|defin"
                 r"|escolh|entr|acess|aguard|copi|memoriz|tro(?:c|qu))\w*\b"
                 rf"| e (?:(?:nao|nunca|jamais) )?(?:{_GIVE}|{_TELL})\b| para \w+[aei]r\b"
                 r"| n[oa]s? (?:seu |sua )?(?:tela|campo|portal|site|sistema|aplicativo|app|pagina|celular)\b"
                 r"| (?:em seguida|depois|por fim|novamente|duas vezes|deve|devera|precisa|tem que|sera|(?:passo |etapa )?\d+)\b)")
ORIGIN = re.compile(r"\b((?:(?:envi|encaminh|mand)(?:ad[oa]s?|ou|amos|aremos|ara?|aram)|cheg(?:ou|a|ar|ue|ara))"
                    r"(?: (?!(?:e|ou|ao|aos|para|com|por)\b)[\w-]+){0,8})(?: por(?: (?!(?:e|ou|ao|aos|para|com)\b)[\w-]+){1,3})?"
                    rf" (?:ao|para) (?:[oa] )?(?:seu |sua )?{_CHANNEL}{_HIS_OWN}{_STEP_GOES_ON}")


# "O token de seis dígitos recebido por SMS": o canal logo depois do particípio também é origem.
CAME_BY = re.compile(r"\b((?:receb|envi|encaminh|mand|ger)[ai]d[oa]s?) (?:por|via|pel[oa]) (?:seu |sua )?"
                     r"(?:sms|e-?mail|mensage(?:m|ns)(?: de texto)?|whatsapp|aplicativo|app)\b(?! (?:d[aeo]s?|por|via|pel[oa]s?)\b)")


def rephrase(sentence: str) -> str:
    """A mesma frase sem artigos em fila, com o pronome depois do verbo e sem o canal de onde o código veio, ou com ele lido como SMS."""
    sentence = PROCLISIS.sub(r"\1 \3-\2", ENDLESS_ARTICLES.sub("a ", sentence))
    received = ORIGIN.sub(r"\1 por sms", sentence)
    bare = CAME_BY.sub(r"\1", received)
    if len(CREDENTIAL.findall(bare)) == len(CREDENTIAL.findall(received)):  # às vezes é o canal que diz que o código é de acesso
        received = bare
    # "No atendimento por voz, leia o código enviado ao número cadastrado" e "enviaremos um número ao seu celular" ficam como estão.
    heard = LISTENING.search(received) or SOMEONE_ASKS.search(received)
    if received != sentence and CREDENTIAL.search(sentence) and (heard or not CREDENTIAL.search(received)):
        return sentence
    return received


def lists_credential(title: str, item: str) -> bool:
    """O item é uma senha, e o título manda entregar o que está na lista: "Entregue ao gestor:" e "- senha do portal"."""
    return ORDER.search(title) is not None and CREDENTIAL_ITEM.match(item) is not None


def keeps_credential(columns: list[str], cells: list[str]) -> bool:
    """A linha desfaz a ordem dos títulos: a célula sob cada um que manda entregar diz só que não. Em "Senha do portal | Gestor |
    Não", com "Tem prazo?" sobre a última, quem recebe está sob "Entregar a", e a ordem fica."""
    return all(KEEPS.fullmatch(cell) for title, cell in zip_longest(columns, cells, fillvalue="") if HANDS.search(title))


def starts_with_order(line: str) -> bool:
    """Um item de lista que começa mandando ("Envie a senha"), e não descrevendo ("Enviar a senha")."""
    verb = FIRST_VERB.match(line)
    return verb is not None and NON_FINITE.match(line, verb.start(1)) is None


def starts_with_recipient(line: str) -> bool:
    """A linha começa por quem recebe, ou por onde: "ao gestor da área", "por telefone"."""
    first = ROLES.match(line)
    return first is not None and first.lastgroup in ("person", "contact", "surface")


def orders_by(sentence: str, channel: re.Pattern) -> bool:
    """Algum verbo de entrega da frase, fora de proibição, usa este canal."""
    roles = [(m.lastgroup, m) for m in ROLES.finditer(sentence)]
    for index, (role, verb) in enumerate(roles):
        if role in ("give", "tell") and not FORBIDDEN_LIST.search(sentence[max(0, verb.start() - 160):verb.start()]):
            following = (m.start() for name, m in roles[index + 1:index + 1 + REACH] if name in VERBS | {"stop"})
            if channel.search(sentence, verb.end(), next(following, len(sentence))):
                return True
    return False
