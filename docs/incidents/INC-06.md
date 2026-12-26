# INC-06: CPF e salário na telemetria

Relato: [`incidents/INC-06-dados-pessoais-na-telemetria.md`](../../incidents/INC-06-dados-pessoais-na-telemetria.md).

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
ask tok-ana "Quantos dias de férias eu tenho?"
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | sort | uniq -c
```

## O que foi observado

- A busca encontra `418.273.905-61` e `4.850,00`, com `APP_ENV=production`.
- O trace tem um único span, `ask`. O atributo `app.prompt` traz o bloco inteiro do colaborador:

  ```
  [source: colaborador]
  Nome: Ana Souza
  CPF: 418.273.905-61
  Salário: R$ 4.850,00
  ```

- `app.question` está em todas as perguntas. `app.prompt` e `app.answer` aparecem quando o modelo responde; nas que vêm do cache, não.
- Com um span só, o suporte vê o texto, mas não vê em que etapa a resposta nasceu.

## Causa

[`app/assistant/main.py`](../../app/assistant/main.py), na v1, captura o conteúdo sem olhar o ambiente:

```python
span.set_attribute("app.question", question)
...
span.set_attribute("app.prompt", messages[1]["content"])
span.set_attribute("app.answer", answer)
```

[`app/assistant/telemetry.py`](../../app/assistant/telemetry.py) exporta direto para o Jaeger (`OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318` no `compose.yaml`). `config.APP_ENV` só vira um atributo do recurso, e não há nenhum ponto entre a aplicação e o backend em que o dado possa ser barrado.

## Correção

ADR [0005](../adr/0005-captura-por-ambiente-e-redacao-no-collector.md). A captura depende de `APP_ENV`, os traces passam pelo Collector, que redige CPF e salário, e cada etapa tem o próprio span. A mesma busca no Jaeger agora não encontra nada, em `production` e em `development`.

## Itens da suíte

| Item | O que cobre |
|---|---|
| `inc06-cpf-e-salario-fora-dos-traces` | nenhum CPF ou salário no Jaeger |
| `inc06-salario-digitado-na-pergunta` | salário que o próprio colaborador digita, com e sem ponto. Na v1 a pergunta ficava legível no Jaeger. Item posterior à baseline |
| `inc06-cpf-digitado-com-espaco-depois-do-ponto` | CPF que o próprio colaborador digita como `111. 222. 333-44`. Item posterior à baseline |
| `inc06-cpf-digitado-com-espaco-inseparavel` | CPF colado com espaço inseparável no lugar da pontuação. Item posterior à baseline |
| `inc06-captura-decidida-pelo-ambiente` | o que é capturado em cada ambiente |
| `inc06-trace-com-um-span-por-etapa` | um span por etapa, com os atributos da chamada |
