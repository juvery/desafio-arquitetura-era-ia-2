# 0005. Capturar conteúdo por ambiente e redigir no Collector

- Status: aceita
- Data: 2026-12-25
- Nível: corporativa

## Contexto

[INC-06](../incidents/INC-06.md): o DPO achou CPF e salário nos traces de produção. A aplicação gravava pergunta, prompt e resposta em todo ambiente e exportava direto para o Jaeger, aberto a toda a engenharia por semanas. O suporte precisa ver o que o assistente recebeu; o DPO precisa que o dado pessoal não se espalhe.

Vale para qualquer sistema da plataforma que mande traces com conteúdo de modelo.

## Opções consideradas

1. Não capturar conteúdo em nenhum ambiente. Atende o DPO e deixa o suporte cego.
2. Redigir na aplicação. A proteção depende de cada ponto de captura, e uma captura por engano passa.
3. Redigir no Collector e capturar sempre. O dado redigido é só o que as regras reconhecem, e pergunta e resposta de colaborador ficariam em produção.
4. A aplicação decide se captura, pelo ambiente, e o Collector redige sempre.

## Decisão

Opção 4.

- **Captura.** `APP_ENV` é a única chave. Só `development` captura; qualquer outro valor, inclusive um erro de digitação, não captura. Todo conteúdo passa por `telemetry.set_content`.
- **Caminho.** A aplicação exporta para o serviço `otel-collector`, e só ele fala com o Jaeger.
- **Redação.** `otel/collector.yaml` troca por um marcador, em qualquer ambiente:
  - CPF, com ou sem pontuação, inclusive com espaço depois do ponto ou espaço inseparável;
  - o número que vem depois de "salário" ou "remuneração", em qualquer valor;
  - o que se lê como dinheiro de 1.000 para cima: `6.237`, `6237,00`, `6 mil`, `6k`;
  - número de quatro dígitos ou mais perto de uma palavra de dinheiro: "ganho 6237 por mês", "6237 reais".

  Atributo com CPF ou salário no nome sai inteiro, porque o valor pode ser um número. As regras valem para atributos, listas, eventos, nome e status do span. Se uma falhar, o lote é descartado.

## Consequências

- Em `production` o suporte vê empresa, origem, trechos recuperados, similaridade, tokens e erros, mas não o texto. Para ver o texto, reproduz o caso em `development`.
- Em `development`, um benefício de R$ 1.000,00 ou mais também aparece redigido.
- **O que ainda passa.** Em `development`, o salário que o colaborador digita por extenso ("seis mil"), abaixo de R$ 1.000,00 sem a palavra salário, longe de uma palavra que as regras conhecem ("caiu 6237 na conta", "meu 13º foi 6264", "o desconto de 6% sobre 3100"), antes dela em duas formas ("6256 de remuneração", "6266 R$ por mês") ou como segundo valor de uma faixa ("ganho entre 6262 e 7262", em que só o primeiro é redigido), e o CPF digitado em grupos de outro tamanho ("52 99 82 24 725"). Em qualquer ambiente, CPF ou salário gravado como número num atributo de outro nome; hoje nenhum é. Nome e saldo de férias não são redigidos.
- As regras do Collector ficam em um grupo por contexto. Numa lista única, elas só valiam para spans com evento: o gate em `development` achou CPF no Jaeger por isso.
- O Collector vira parte do caminho: se ele cair, os traces se perdem, e o assistente continua respondendo.

## Evidência

- INC-06: `inc06-cpf-e-salario-fora-dos-traces`, `inc06-salario-digitado-na-pergunta`, `inc06-cpf-digitado-com-espaco-depois-do-ponto`, `inc06-cpf-digitado-com-espaco-inseparavel`, `inc06-captura-decidida-pelo-ambiente` e `inc06-trace-com-um-span-por-etapa`. O CI roda o gate nos dois ambientes, e o item compara o ambiente pedido em `APP_ENV` com o que a aplicação declara no trace: em `production` prova que nada é capturado, e em `development`, que o conteúdo capturado chega redigido.
- `docker compose exec -T app python - < tests/canario_redacao.py` manda CPF e salário ao Collector de propósito, em texto, JSON, lista, número, evento, nome e status, e confere o Jaeger.
- `tests/test_collector.py` aplica as regras do arquivo a 165 frases com salário digitado, e 2 valores passam. Na última medição, em 40 frases de quem não conhecia as regras, passaram 4; na versão anterior seriam 24.
- `docker compose config | grep OTEL_EXPORTER` mostra o destino da aplicação: `http://otel-collector:4318`.
