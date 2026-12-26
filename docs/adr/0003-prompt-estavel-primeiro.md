# 0003. Pôr no fim do system prompt o que muda a cada chamada

- Status: aceita
- Data: 2026-12-25
- Nível: software

## Contexto

[INC-04](../incidents/INC-04.md): desde 12/08 a data e a hora, com microssegundos, abriam o system prompt. O prompt caching do provider é por prefixo e começa em 1.024 tokens, então nenhuma chamada reaproveitava nada: `cached_tokens` 0 e US$ 0,0045 por chamada, contra US$ 0,0013 antes da mudança.

A data e a hora precisam continuar em toda chamada.

## Opções consideradas

1. Arredondar a data para o dia e mantê-la no início. O prefixo valeria por um dia, mas o modelo perderia a hora.
2. Data e hora no fim do system prompt, depois do manual.
3. Data e hora na mensagem do usuário, perto da pergunta.

## Decisão

Opção 2. O manual, que é igual para todas as empresas, vem primeiro; a data e a hora, depois; e, por fim, a mensagem do usuário, com pergunta, empresa e trechos.

A opção 3 daria o mesmo prefixo, mas poria uma informação da plataforma ao lado do texto que o colaborador escreve.

## Consequências

- O prefixo é um só para as duas empresas. O manual tem 5.762 caracteres, ou 1.441 tokens na conta do provider. Ele lê do cache em blocos de 128, e por isso `cached_tokens` é 1.408.
- O ganho depende da ordem. Qualquer texto variável antes do manual traz o INC-04 de volta, sem erro nenhum.
- A primeira chamada depois de 5 minutos sem uso paga o preço cheio.

## Evidência

| Segunda chamada seguida | `cached_tokens` | `cost_usd` | `duration_ms` |
|---|---|---|---|
| `v1-baseline` | 0 | 0,0045175 | 1.369 |
| `main` | 1.408 | 0,0013495 | 805 |

- INC-04: `inc04-prefixo-lido-do-cache-do-provider` exige `cached_tokens` de pelo menos 1.024 em `/admin/calls`.
- A data e a hora no que o modelo recebe: `inc06-captura-decidida-pelo-ambiente`, quando o gate roda em `development`, e o teste `test_so_o_fim_do_system_prompt_muda_entre_chamadas`, em `tests/test_app.py`.
