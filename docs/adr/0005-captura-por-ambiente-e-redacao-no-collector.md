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
- **Redação.** `otel/collector.yaml` troca, em qualquer ambiente: CPF, com ou sem pontuação; salário pelo rótulo, em qualquer formato; e todo valor a partir de R$ 1.000,00, para pegar salário sem rótulo. Vale para atributos, listas, eventos, nome e status do span. Se uma regra falhar, o lote é descartado.

## Consequências

- Em `production` o suporte vê empresa, origem, trechos recuperados, similaridade, tokens e erros, mas não o texto. Para ver o texto, reproduz o caso em `development`.
- Em `development`, um benefício de R$ 1.000,00 ou mais também aparece redigido.
- Nome e saldo de férias não são redigidos. CPF como atributo numérico e salário sem rótulo abaixo de R$ 1.000,00 também passariam.
- As regras do Collector ficam em um grupo por contexto. Numa lista única, elas só valiam para spans com evento: o gate em `development` achou CPF no Jaeger por isso.
- O Collector vira parte do caminho: se ele cair, os traces se perdem, e o assistente continua respondendo.

## Evidência

- INC-06: `inc06-cpf-e-salario-fora-dos-traces`, `inc06-captura-decidida-pelo-ambiente` e `inc06-trace-com-um-span-por-etapa`. O CI roda o gate nos dois ambientes, e o item compara o ambiente pedido em `APP_ENV` com o que a aplicação declara no trace: em `production` prova que nada é capturado, e em `development`, que o conteúdo capturado chega redigido.
- `docker compose exec -T app python - < tests/canario_redacao.py` manda CPF e salário ao Collector de propósito, em texto, JSON, lista, evento, nome e status, e confere o Jaeger.
- `docker compose config | grep OTEL_EXPORTER` mostra o destino da aplicação: `http://otel-collector:4318`.
