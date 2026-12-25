# 0002. Mudar documento, índice e respostas guardadas na mesma transação

- Status: aceita
- Data: 2026-12-25
- Nível: software

## Contexto

[INC-03](../incidents/INC-03.md): o RH removeu o `auxilio-academia`, e o assistente continuou oferecendo R$ 80,00. A pergunta já feita vinha do cache (`exact_cache`), e a pergunta nova, do índice (`model`): `reindex` só percorria os documentos que existem e não tocava nos caches.

Trechos e respostas guardadas são estado derivado dos documentos.

## Opções consideradas

1. Prazo de validade nas respostas. Um benefício revogado continuaria valendo até o prazo vencer.
2. Apagar as respostas da empresa quando a base muda. Sobra uma corrida: uma pergunta em andamento durante a remoção grava a resposta antiga depois da limpeza.
3. Apagar só as respostas que citam o documento alterado. Não alcança um "não encontrei" que um documento novo passaria a responder.
4. Uma versão da base por empresa, dentro do escopo do cache.

## Decisão

Opção 4, com a limpeza da 2.

- `knowledge.changing` abre uma transação por mudança: documento, trechos, versão e caches mudam juntos, ou nada muda. Se o provider cair no meio de uma publicação, a base fica como estava, e o RH repete.
- `reindex` compara os dois lados: indexa o que é novo ou mudou, apaga os trechos do que não existe mais e pula o que está igual.
- A versão só cresce, e só quando algum trecho muda. O `/ask` lê a versão antes de buscar os trechos: uma resposta que atravessa uma mudança é gravada na versão antiga e nunca é servida.
- A versão também marca que a empresa já recebeu a carga inicial. Ela sobrevive à remoção do último documento, então reiniciar a aplicação não traz de volta uma base que o RH esvaziou.
- As respostas da empresa são apagadas na mesma transação, para o texto revogado também sair do banco.

## Consequências

- Publicar ou remover um documento esfria o cache da empresa inteira. Com mudanças de base raras diante do volume de perguntas, o custo é uma chamada a mais por pergunta frequente.
- Republicar um documento igual não custa nada: a versão não muda e o cache fica.
- As mudanças de uma mesma empresa acontecem uma por vez, inclusive a chamada de embeddings.

## Evidência

- INC-03: `inc03-revogado-pergunta-ja-feita`, `inc03-revogado-pergunta-nova` e `inc03-versao-nova-substitui-a-antiga` (que também confere que um trecho retirado na versão nova não volta).
- Idempotência: `republicar-sem-mudanca-mantem-o-cache`.
- Reinício: `python3 tests/reinicio_com_base_vazia.py`, num ambiente descartável, confere que a versão alterada e a base esvaziada continuam como o RH deixou. Roda no CI.
- No banco, depois da remoção: `SELECT DISTINCT doc_id FROM chunks WHERE tenant_id = 'estrela'` não traz `auxilio-academia`.
