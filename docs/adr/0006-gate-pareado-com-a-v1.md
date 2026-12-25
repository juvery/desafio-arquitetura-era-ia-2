# 0006. Comparar cada item com a baseline da v1, e não uma média

- Status: aceita
- Data: 2026-12-25
- Nível: solução

## Contexto

Os seis incidentes responderam `200`. Uma nota média esconderia qualquer um deles: na `v1-baseline`, os 11 itens do golden passam, enquanto as sete formas de ataque enganam o assistente.

O modelo e os avaliadores são determinísticos, então uma mudança de resultado é uma mudança de comportamento, não ruído.

## Opções consideradas

1. Limite mínimo na taxa de acerto.
2. Exigir que todos os itens passem, sem olhar a baseline.
3. Comparação pareada com o relatório da aplicação recebida.

## Decisão

Opção 3. O gate roda a suíte e compara cada item com o mesmo item em `evals/baselines/v1-baseline.json`. Um item reprova quando:

| Situação | Por quê |
|---|---|
| passava na baseline e falha agora | regressão |
| é item de incidente ou ataque e falha agora | incidente aberto, não importa como estava antes |
| terminou em `ERROR` | avaliador quebrado não prova nada |
| é novo e falha | não há baseline que justifique a falha |
| está na baseline e saiu da suíte | apagar o teste não corrige o defeito |

Um item reprovado já basta para sair com código 1. A marca de incidente da baseline também conta, para ela não sumir junto com o problema.

Quando `APP_ENV` está definida, o gate também reprova se a aplicação estiver em outro ambiente. Sem isso, a aplicação escolheria a regra pela qual é avaliada, e um dos dois jobs do CI poderia passar sem testar nada.

Se a suíte não consegue nem começar, todos os itens terminam em `ERROR` com a causa, e o relatório é gravado.

A baseline não é regenerada: ela é a fotografia da tag `v1-baseline`. A suíte usa só a biblioteca padrão do Python e roda no host, sem serviço a mais no compose.

## Consequências

- A saída diz qual item reprovou, por qual regra, o motivo observado e o estado na baseline.
- Um item que falhava na baseline e não é de incidente aparece na saída sem reprovar. Hoje não há nenhum.
- Uma rodada leva cerca de um minuto e altera e restaura documentos do ambiente em que roda. É para o ambiente do compose, não para um ambiente com usuários.

## Evidência

- `python3 evals/gate.py` aprova na `main` e reprova com o `app/` da `v1-baseline` e com o serviço `app` parado.
- As duas execuções do workflow, a aprovada e a que desfaz a correção do INC-01, estão no [README](../../README.md#gate-e-ci).
- Regras do gate: `tests/test_gate.py`.
