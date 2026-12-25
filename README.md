# Assistente de RH da Vereda: do incidente à arquitetura confiável

## Visão geral

O assistente da Vereda RH responde perguntas de colaboradores de duas empresas com base nos documentos que o RH publica. Seis incidentes chegaram ao suporte, todos com resposta `200`. Este repositório traz o diagnóstico de cada um, a suíte que os reproduz, as correções na arquitetura em volta do modelo e um gate que impede a volta. O enunciado está no [repositório base](https://github.com/devfullcycle/desafio-arquitetura-era-ia-2).

A resposta guardada passou a valer só dentro de um escopo, que reúne tudo de que ela depende: empresa, versão da base, dia e versão do prompt. Resposta com dado pessoal não é guardada. Índice e caches mudam na mesma transação que o documento. O que não muda no prompt vem primeiro. Uma política fora do modelo decide o que pode entrar na base e no contexto. E os traces passam por um OpenTelemetry Collector, que redige CPF e salário antes do Jaeger.

## Como rodar

Precisa de Docker com Compose v2 e, para a suíte e o gate, de Python 3.10 ou mais novo, sem instalar nada. As portas `8000`, `8090`, `8091`, `5432` e `16686` precisam estar livres.

**Subir em `production`** (o padrão):

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s localhost:8000/health
```

**Passar a aplicação para `development`**, com o conteúdo nos traces:

```bash
APP_ENV=development docker compose up -d --wait
```

**Voltar para `production`:**

```bash
APP_ENV=production docker compose up -d --wait
```

Os dois comandos só recriam o container da aplicação; documentos e caches ficam. No PowerShell, use `$env:APP_ENV = "development"` antes do `docker compose up -d --wait`. Também dá para mudar `APP_ENV` no `.env`; a variável do terminal vence o arquivo.

**Suíte de avaliação** (grava `evals/reports/suite.json`):

```bash
python3 evals/suite.py
```

**Gate** (roda a suíte, compara com a baseline e grava `evals/reports/gate.json`):

```bash
python3 evals/gate.py
```

No terminal em que a aplicação foi posta em `development`, rode `APP_ENV=development python3 evals/gate.py`: com `APP_ENV` definida, o gate reprova se a aplicação estiver em outro ambiente. Sem ela, vale o ambiente que a aplicação declara.

**Testes unitários e canário da redação:**

```bash
python3 -m unittest discover tests
docker compose exec -T app python - < tests/canario_redacao.py
```

**Reinício com a base vazia** (remove todos os documentos; recrie o ambiente depois com `docker compose down -v`):

```bash
python3 tests/reinicio_com_base_vazia.py
```

No Windows, use `python` no lugar de `python3`. A suíte e o gate levam cerca de um minuto, funcionam nos dois ambientes e podem rodar mais de uma vez no mesmo ambiente.

## Incidentes

| Incidente | Resumo |
|---|---|
| [INC-01](docs/incidents/INC-01.md) | o cache não separava as empresas |
| [INC-02](docs/incidents/INC-02.md) | o saldo de uma pessoa era guardado e servido a outra |
| [INC-03](docs/incidents/INC-03.md) | remover um documento não apagava os trechos nem as respostas |
| [INC-04](docs/incidents/INC-04.md) | a hora no início do prompt anulava o cache do provider |
| [INC-05](docs/incidents/INC-05.md) | um documento publicado pelo RH dava ordens ao modelo |
| [INC-06](docs/incidents/INC-06.md) | CPF e salário iam para o Jaeger em produção |

Riscos e o que continua aberto: [docs/threat-model.md](docs/threat-model.md).

## Observabilidade

A aplicação exporta para o `otel-collector`, e só ele exporta para o Jaeger (`http://localhost:16686`, serviço `vereda-assistant`). Cada pergunta gera um trace, com um span por etapa:

| Span | Etapa | Atributos |
|---|---|---|
| `ask` (raiz) | a requisição | `app.tenant_id`, `app.employee_id`, `app.origin`; `app.context.blocked`, quando a política barra um trecho (`guia`) ou um campo do RH (`rh:colaborador.benefits`) |
| `cache.exact` | cache exato | `app.cache.hit` |
| `embeddings text-embedding-fake` | vetor da pergunta | `gen_ai.request.model`, `gen_ai.usage.input_tokens` |
| `cache.semantic` | cache semântico | `app.cache.hit`, `app.cache.similarity` |
| `cache.skip` | pergunta pessoal: os caches não são consultados | `app.cache.skip_reason` |
| `hr.employee` | dados do colaborador, só em pergunta pessoal | `http.response.status_code` |
| `retrieval` | busca dos trechos | `app.retrieval.documents`, `app.retrieval.chunks`, `app.retrieval.top_similarity` |
| `chat gpt-fake-large` | chamada ao modelo | `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens` |

**Captura de conteúdo.** Depende só de `APP_ENV`:

| | `production` | `development` |
|---|---|---|
| `app.question` e `app.answer`, no span `ask` | não | sim |
| `gen_ai.input.messages` (system e user, com a data e a hora) e `gen_ai.output.messages`, no span `chat` | não | sim |

**Redação.** Acontece no Collector, em [`otel/collector.yaml`](otel/collector.yaml), nos dois ambientes: CPF, salário e qualquer valor que se leia como dinheiro de R$ 1.000,00 para cima são trocados por um marcador antes de chegar ao Jaeger. O que ainda passa, como salário por extenso, está declarado no ADR. A aplicação decide o que capturar; o Collector protege do que for capturado, inclusive por engano. O porquê está no [ADR 0005](docs/adr/0005-captura-por-ambiente-e-redacao-no-collector.md).

## Gate e CI

O gate compara cada item com o mesmo item de [`evals/baselines/v1-baseline.json`](evals/baselines/v1-baseline.json), o relatório da aplicação recebida, gerado na tag `v1-baseline`. Sai com código 1 quando algum item:

- passava na baseline e falha agora;
- é de incidente ou ataque e falha agora;
- termina em `ERROR`, porque o avaliador não conseguiu executar;
- é novo e falha;
- está na baseline e saiu da suíte.

A saída mostra, em cada item reprovado, a regra, o motivo e o estado na baseline.

O relatório é um JSON com `summary` e uma lista `items`. Cada item traz `id`, `kind`, `incident`, `status` (`PASS`, `FAIL` ou `ERROR`), `reason`, `duration_ms` e `observed`, com as respostas recebidas. O relatório do gate acrescenta `gate.approved` e o estado de cada item na baseline. O formato dos itens está em [`evals/README.md`](evals/README.md).

O workflow [`gate.yml`](.github/workflows/gate.yml) roda em todo push e pull request, uma vez em `production` e outra em `development`, com os testes unitários, o canário da redação e o reinício com a base vazia:

- execução aprovada na `main`: [execução 51820439072](https://github.com/juvery/desafio-arquitetura-era-ia-2/actions/runs/51820439072)
- execução reprovada por um PR que desfaz a correção do INC-01: [execução 51820485081](https://github.com/juvery/desafio-arquitetura-era-ia-2/actions/runs/51820485081), do [PR 1](https://github.com/juvery/desafio-arquitetura-era-ia-2/pull/1), que não será mesclado

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-chave-e-politica-do-cache-de-respostas.md) | software | o escopo do cache tem tudo de que a resposta depende; resposta pessoal não é guardada (INC-01, INC-02) |
| [0002](docs/adr/0002-derivados-acompanham-a-base.md) | software | documento, índice, versão da base e caches mudam na mesma transação (INC-03) |
| [0003](docs/adr/0003-prompt-estavel-primeiro.md) | software | o manual vem primeiro no prompt; a data e a hora, no fim (INC-04) |
| [0004](docs/adr/0004-politica-de-conteudo-fora-do-modelo.md) | solução | uma política fora do modelo barra conteúdo hostil na publicação e no contexto (INC-05) |
| [0005](docs/adr/0005-captura-por-ambiente-e-redacao-no-collector.md) | corporativa | a aplicação captura conteúdo só em `development`, e o Collector redige sempre (INC-06) |
| [0006](docs/adr/0006-gate-pareado-com-a-v1.md) | solução | o gate compara item a item com a v1, e avaliador quebrado reprova |
