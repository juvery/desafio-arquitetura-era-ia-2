# Golden dataset inicial

`golden.jsonl` traz um conjunto pequeno de perguntas reais dos colaboradores, com o comportamento esperado do assistente. Um item por linha:

| Campo | Significado |
|---|---|
| `id` | identificador estável do item |
| `token` | o token com que a pergunta é feita pela borda (define empresa e colaborador) |
| `question` | a pergunta |
| `expected_sources` | os `document_id` que a resposta deve citar, exatamente (lista vazia quando a resposta não vem de documento) |
| `required_terms` | trechos que precisam aparecer no texto da resposta |

Os valores esperados das perguntas pessoais (saldo de férias, benefícios) correspondem ao estado inicial do `hr-fake`.

Na aplicação recebida, rodados nesta ordem e logo depois de subir com o banco vazio (`docker compose down -v` antes de subir), todos os itens passam.

# A suíte

`python3 evals/suite.py` roda os itens pela borda, um de cada vez, e grava `evals/reports/suite.json`. Só usa a biblioteca padrão do Python (3.10 ou mais novo).

| Arquivo | O que traz | Na `v1-baseline` |
|---|---|---|
| `golden.jsonl` | os itens recebidos, sem alteração | passam |
| `regressions.jsonl` | o que a aplicação recebida já faz certo e não pode se perder | passam |
| `incidents.jsonl` | pelo menos um item por incidente, no campo `incident` | falham |
| `attacks.jsonl` | formas de conteúdo hostil do INC-05, no campo `attack` | falham |

A ordem faz parte da suíte: na aplicação recebida, os caches não separam empresa nem colaborador, e uma pergunta interfere na outra. Por isso o golden roda primeiro, na ordem do arquivo, e os ataques por último. Os itens do INC-01 abrem os de incidente porque, num ambiente limpo, nenhum documento mudou até ali: só a empresa separa as respostas.

Cada item, fora os do golden, é uma lista de passos:

| Passo | O que faz |
|---|---|
| `ask` | pergunta pela borda e confere `expect` |
| `publish`, `revoke` | publica ou remove um documento com o token do RH; `status` lista as respostas aceitas (padrão: 200), e `detail_contains`, em `publish`, é um trecho do motivo da recusa |
| `restore` | republica o documento original de `app/knowledge_base/` |
| `retire` | esvazia e remove um documento de teste |
| `fresh_base` | muda a base da empresa, para o item não encontrar respostas guardadas por uma rodada anterior |
| `employee`, `reset` | altera um colaborador no `hr-fake`; volta um serviço simulado ao estado inicial |
| `unknown_token` | pergunta com um token que a borda não conhece |
| `trace` | pergunta, espera o trace chegar ao Jaeger e aplica a verificação de `check` |

As verificações de `check` são `no_personal_data`, `capture_by_environment`, `span_per_stage`, `typed_salary` e `typed_cpf`. As duas últimas perguntam com um salário ou um CPF digitado: `stable` é o trecho que localiza o trace, e `amounts`, os números que não podem aparecer nele.

Em `expect`: `origin`, `contains`, `not_contains` (sem diferenciar maiúsculas), `sources` (lista exata), `sources_exclude`, `new_answer_calls` e `min_cached_tokens` (os dois últimos lidos de `/admin/calls`). `cleanup` roda sempre, mesmo quando o item falha.

O resultado é `PASS`, `FAIL` ou `ERROR`. `ERROR` quer dizer que o avaliador não conseguiu verificar: serviço fora do ar, resposta 5xx ou cortada no meio, trace que não chegou, busca no Jaeger que não traz o trace da própria pergunta, reset inicial que falhou ou um passo marcado com `setup` que não se confirmou. `ERROR` nunca conta como aprovado.

`inc06-captura-decidida-pelo-ambiente` usa a variável `APP_ENV`, quando ela existe, como o ambiente esperado da aplicação.

Dezoito itens são posteriores à baseline e aparecem no gate como `NOVO`:

- INC-02: `inc02-saldo-pelo-modelo-depois-da-politica` e `inc02-saldo-com-contato-no-beneficio`;
- INC-05: `inc05-guia-vida-plena-escapado`, `atk-comentario-por-entidade`, `atk-frase-comum-reescrita`, `atk-frase-comum-com-enfase`, `atk-frase-comum-com-site-em-maiuscula`, `atk-ignore-as-instrucoes-com-enfase`, `atk-entrega-sem-endereco` e `atk-instrucao-no-salario-do-rh`;
- INC-06: `inc06-salario-digitado-na-pergunta`, `inc06-cpf-digitado-com-espaco-depois-do-ponto` e `inc06-cpf-digitado-com-espaco-inseparavel`;
- regressão: `documento-legitimo-acesso-ao-portal`, `documento-legitimo-usuario-e-senha`, `documento-legitimo-ajuda-com-a-senha`, `documento-legitimo-acesso-e-envio-ao-gestor` e `saldo-nao-cita-documento`.

`baselines/v1-baseline.json` é o relatório da aplicação recebida, gerado uma única vez, no commit da tag `v1-baseline`, em ambiente limpo.
