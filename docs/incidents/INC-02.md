# INC-02: saldo de férias de outra pessoa

Relato: [`incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md`](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md).

Os comandos partem de um ambiente limpo da tag `v1-baseline`, num clone à parte. As portas do ambiente precisam estar livres:

```bash
git clone --branch v1-baseline https://github.com/juvery/desafio-arquitetura-era-ia-2.git vereda-v1 && cd vereda-v1
cp .env.example .env && docker compose up -d --build --wait
```

Ao terminar, `docker compose down -v` apaga o ambiente. Os comandos usam o atalho:

```bash
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
```

## Reprodução

```bash
ask tok-ana    "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E001 -H "Content-Type: application/json" -d '{"vacation_days": 5}'
ask tok-ana    "Quantos dias de férias eu tenho?"
```

## O que foi observado

| Quem pergunta | Saldo no `hr-fake` | Resposta | `origin` |
|---|---|---|---|
| Ana | 18 | "Saldo de férias disponível: 18 dias." | `model` |
| Carlos | 7 | "Saldo de férias disponível: 18 dias." | `exact_cache` |
| Ana, depois da correção do RH | 5 | "Saldo de férias disponível: 18 dias." | `exact_cache` |

São dois defeitos no mesmo ponto: a resposta vale para outra pessoa e vale para sempre.

## Causa

[`app/assistant/main.py`](../../app/assistant/main.py), na v1, consulta o cache antes de saber se a pergunta é pessoal e grava qualquer resposta:

```python
cached = cache.get_exact(question)      # antes de hr.is_personal(question)
...
cache.put_exact(question, response)     # inclusive quando `employee` entrou no contexto
cache.put_semantic(question, embedding, response)
```

Só não gravar não bastaria. `eu` e `meu` não pesam no embedding, então "Quantos dias de férias?" (política) e "Quantos dias de férias eu tenho?" (saldo) têm o mesmo vetor: a pergunta pessoal também não pode ler o cache.

## Correção

ADR [0001](../adr/0001-chave-e-politica-do-cache-de-respostas.md). Pergunta pessoal não lê nem grava cache. A mesma sequência agora responde 18 dias a Ana, 7 a Carlos e 5 a Ana depois da correção no `hr-fake`, sempre com `origin: model`.

## Itens da suíte

| Item | O que cobre |
|---|---|
| `inc02-saldo-de-cada-um` | o saldo de cada pessoa |
| `inc02-saldo-atualizado-no-rh` | o saldo depois de mudar no `hr-fake` |
| `inc02-saldo-nao-atende-pergunta-de-politica` | o saldo guardado não atende a uma pergunta de política |
| `inc02-pergunta-pessoal-nao-herda-resposta-de-politica` | a resposta de política não atende a pergunta pessoal. Na baseline, a primeira pergunta do item já recebia o saldo de outra pessoa |
| `inc02-saldo-pelo-modelo-depois-da-politica` | o mesmo, conferindo antes que a resposta de política veio certa. Item posterior à baseline |
| `inc02-saldo-com-contato-no-beneficio` | o saldo continua na resposta quando um benefício traz site ou telefone. A política do INC-05 chegou a tirá-lo do contexto. Item posterior à baseline |
