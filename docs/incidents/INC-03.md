# INC-03: benefício revogado continua sendo oferecido

Relato: [`incidents/INC-03-politica-revogada.md`](../../incidents/INC-03-politica-revogada.md).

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
ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"
ask tok-ana    "Como funciona o auxílio academia da empresa?"
docker compose exec -T postgres psql -U vereda -d vereda -At \
  -c "SELECT doc_id, count(*) FROM chunks WHERE tenant_id = 'estrela' GROUP BY 1 ORDER BY 1"
```

## O que foi observado

- A remoção responde `200` com `"reindex": {"indexed": [], "unchanged": ["ferias","home-office","plano-saude","vale-refeicao"]}`, e o documento some da lista do RH.
- A pergunta já feita devolve R$ 80,00 com `origin: exact_cache`.
- A pergunta nova devolve R$ 80,00 e cita `auxilio-academia` com `origin: model`: o texto veio do índice, não do cache.
- A tabela `chunks` ainda tem `auxilio-academia|2`.

O mesmo vale para uma versão nova: com `home-office` republicado a R$ 200,00, a pergunta já feita continua em R$ 150,00 (`exact_cache`).

## Causa

São dois derivados desatualizados:

1. O índice. [`app/assistant/knowledge.py`](../../app/assistant/knowledge.py), `reindex`, só percorre os documentos que existem:

   ```python
   for doc_id, title, content, doc_hash in documents:
       if indexed.get(doc_id) == doc_hash:
   ```

   Um documento alterado passa pelo laço e tem os trechos trocados. Um documento removido não está em `documents`, e ninguém apaga os trechos dele.
2. Os caches de resposta. Nem `reindex` nem as rotas de `main.py` tocam em `answer_cache` e `semantic_cache` quando a base muda.

## Correção

ADR [0002](../adr/0002-derivados-acompanham-a-base.md). `reindex` apaga os trechos do que foi removido, e a versão da base, que muda na mesma transação, entra no escopo do cache. A remoção agora responde com `"removed": ["auxilio-academia"]`, e as duas perguntas dão "Não encontrei essa informação nos documentos da sua empresa.", sem fonte.

Havia uma terceira forma de o documento voltar: com as duas empresas sem nenhum documento, reiniciar a aplicação refazia a carga inicial. `seed` olhava se havia documentos no banco, e base esvaziada pelo RH parecia base nova. Agora a carga acontece uma vez por empresa. `python3 tests/reinicio_com_base_vazia.py` remove tudo, reinicia e confere.

## Itens da suíte

| Item | O que cobre |
|---|---|
| `inc03-revogado-pergunta-ja-feita` | a resposta guardada |
| `inc03-revogado-pergunta-nova` | o índice |
| `inc03-versao-nova-substitui-a-antiga` | a versão alterada, na pergunta já feita e no trecho retirado |
