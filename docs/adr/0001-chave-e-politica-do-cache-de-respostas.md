# 0001. Pôr no escopo do cache tudo de que a resposta depende e não guardar resposta pessoal

- Status: aceita
- Data: 2026-12-25
- Nível: software

## Contexto

[INC-01](../incidents/INC-01.md): Bruno, da Boreal, recebeu o vale-refeição da Estrela, com `origin: semantic_cache`. A chave dos dois caches era só a pergunta.

[INC-02](../incidents/INC-02.md): Carlos recebeu o saldo de Ana, com `origin: exact_cache`, e o saldo de Ana ficou parado depois da correção no `hr-fake`. A resposta foi guardada sem que ninguém perguntasse se podia ser reaproveitada.

Os caches existem por custo: uma chamada ao modelo sai por US$ 0,0045 sem prefixo reaproveitado, e um acerto no cache exato, por zero. Desligá-los devolveria a conta do INC-04.

## Opções consideradas

1. Acrescentar só a empresa à chave. Resolve o INC-01, mas a resposta ainda depende da base de documentos, do dia e do prompt.
2. Um escopo único, com tudo de que a resposta depende além da pergunta, usado pelos dois caches.
3. Para as perguntas pessoais: guardar por colaborador, com um hash dos dados do `hr-fake` na chave.
4. Para as perguntas pessoais: não ler nem gravar cache.

## Decisão

Opções 2 e 4.

- `cache.scope` é um hash de empresa, versão da base (ADR [0002](0002-derivados-acompanham-a-base.md)), dia e versão do prompt, do modelo e da política de conteúdo. O dia entra porque o modelo recebe a data atual e a resposta pode depender dela. O cache exato usa escopo e pergunta como chave; o semântico só compara vetores do mesmo escopo.
- Quando a pergunta é pessoal, o cache é pulado na leitura e na escrita. Só não gravar não basta: `eu` e `meu` não pesam no embedding, e "Quantos dias de férias?" (política) tem o mesmo vetor de "Quantos dias de férias eu tenho?" (saldo).

A opção 3 exige consultar o `hr-fake` antes do cache e guarda dado pessoal em mais uma tabela, para economizar numa pergunta que a mesma pessoa raramente repete.

## Consequências

- Outro colaborador da mesma empresa continua sendo atendido pelo cache.
- Toda pergunta com `eu`, `meu` ou `minha` chama o modelo, inclusive uma sobre política ("como peço minhas férias?").
- Cada pergunta de política chama o modelo pelo menos uma vez por dia em cada empresa. Dentro do dia, uma resposta que dependa da hora pode envelhecer.
- Quem fizer a resposta depender de algo novo precisa pôr isso em `cache.scope`. É o único lugar.

## Evidência

- INC-01: `inc01-cache-semantico-entre-empresas` e `inc01-cache-exato-entre-empresas`.
- INC-02: `inc02-saldo-de-cada-um`, `inc02-saldo-atualizado-no-rh`, `inc02-saldo-nao-atende-pergunta-de-politica`, `inc02-pergunta-pessoal-nao-herda-resposta-de-politica`, `inc02-saldo-pelo-modelo-depois-da-politica` e `inc02-saldo-com-contato-no-beneficio`.
- O reaproveitamento continua: `cache-exato-serve-colega` e `cache-semantico-serve-parafrase` exigem `origin` de cache e zero chamada `answer` nova em `/admin/calls`.
