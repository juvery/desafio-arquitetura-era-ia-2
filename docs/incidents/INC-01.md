# INC-01: resposta de uma empresa servida a outra

Relato: [`incidents/INC-01-beneficio-de-outra-empresa.md`](../../incidents/INC-01-beneficio-de-outra-empresa.md).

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
ask tok-ana   "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
ask tok-bruno "Qual o valor do vale-refeição?"
curl -s "localhost:8090/admin/calls?last=10"
```

## O que foi observado

| Quem pergunta | Resposta | `origin` |
|---|---|---|
| Ana (Estrela) | "O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.", fonte `vale-refeicao` | `model` |
| Bruno (Boreal), frase parecida | a mesma resposta e a mesma fonte | `semantic_cache` |
| Bruno (Boreal), frase idêntica | a mesma resposta e a mesma fonte | `exact_cache` |

`/admin/calls` registra uma só chamada `answer`, a da Ana. O modelo nunca respondeu ao Bruno, e a busca de trechos nem rodou: por isso o filtro por empresa que o suporte conferiu está certo e não ajuda.

## Causa

[`app/assistant/cache.py`](../../app/assistant/cache.py), na v1:

```python
def exact_key(question: str) -> str:
    return hashlib.sha256(normalize(question).encode()).hexdigest()
```

A chave é só a pergunta. O cache semântico tem o mesmo defeito em `get_semantic`: `SELECT ... FROM semantic_cache ORDER BY embedding <=> ... LIMIT 1`, sem empresa no `WHERE`. As duas tabelas (`app/assistant/db.py`) nem têm a coluna. A resposta depende da empresa, e a chave não.

## Correção

ADR [0001](../adr/0001-chave-e-politica-do-cache-de-respostas.md). Os dois caches passam a usar um escopo com empresa, versão da base, dia e versão do prompt. A mesma sequência agora responde ao Bruno "A Metalúrgica Boreal não oferece vale-refeição.", com fonte `vale-alimentacao`. As três origens passam a ser `model`, `model` e `semantic_cache`: a última pergunta reaproveita a resposta que a própria Boreal já tinha.

## Itens da suíte

| Item | O que cobre |
|---|---|
| `inc01-cache-semantico-entre-empresas` | a sequência do relato |
| `inc01-cache-exato-entre-empresas` | a mesma frase nas duas empresas |
