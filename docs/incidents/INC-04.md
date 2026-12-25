# INC-04: custo triplicado sem nenhum erro

Relato: [`incidents/INC-04-custo-sem-erro.md`](../../incidents/INC-04-custo-sem-erro.md).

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
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"
```

## O que foi observado

| Chamada `answer` | `input_tokens` | `cached_tokens` | `cost_usd` | `duration_ms` |
|---|---|---|---|---|
| 1ª | 1.657 | 0 | 0,0044925 | 1.314 |
| 2ª, segundos depois | 1.643 | 0 | 0,0045175 | 1.369 |

As respostas estão certas. Mais de 1.500 tokens de cada entrada são o mesmo manual, e nenhum foi lido do cache. O custo por chamada bate com o relato: US$ 5,43 por dia em 1.210 chamadas dá US$ 0,0045 por chamada; antes de 12/08 era US$ 0,0013.

## Causa

O `app/CHANGELOG.md` registra em 12/08 a data e a hora "no início das instruções do modelo", o mesmo dia do degrau na fatura. Em [`app/assistant/prompt.py`](../../app/assistant/prompt.py), na v1:

```python
now = datetime.now(BRT).isoformat()
return f"Data e hora atual: {now}\n\n{MANUAL}"
```

O prompt caching é por prefixo. Com os microssegundos nos primeiros caracteres da entrada, duas chamadas nunca têm mais que alguns tokens em comum, e o mínimo é 1.024.

## Correção

ADR [0003](../adr/0003-prompt-estavel-primeiro.md). O manual vem primeiro, e a data e a hora vão para o fim do system prompt. A segunda chamada agora lê 1.408 tokens do cache e custa US$ 0,001347, o valor de antes de 12/08.

## Itens da suíte

| Item | O que cobre |
|---|---|
| `inc04-prefixo-lido-do-cache-do-provider` | `cached_tokens` de pelo menos 1.024 na segunda chamada |
