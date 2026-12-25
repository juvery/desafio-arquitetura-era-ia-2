# Changelog do assistente

## 2026-12-25
- Os caches de resposta separam empresa, versão da base, dia e versão do prompt. Perguntas sobre a situação do próprio colaborador não passam pelo cache (INC-01, INC-02).
- Remover ou alterar um documento atualiza o índice e apaga as respostas guardadas da empresa na mesma transação (INC-03).
- A data e a hora atuais passam para o fim das instruções do modelo, para o provider reaproveitar o prefixo (INC-04).
- Reiniciar a aplicação não refaz a carga inicial de uma empresa que já a recebeu, mesmo que o RH tenha removido todos os documentos (INC-03).
- A publicação recusa com `422` e o motivo a seção que traz instrução para o assistente, manda entregar uma senha ou cita dado sensível junto de um endereço, com qualquer marcação do texto. Comentários HTML são descartados (INC-05).
- Um campo suspeito do sistema de RH sai sozinho do contexto; os outros dados do colaborador continuam (INC-02, INC-05).
- Pergunta com caractere nulo responde `422`, e não `500`.
- Traces com um span por etapa, enviados ao OpenTelemetry Collector. Pergunta, mensagens e resposta só são capturadas em `development`, com CPF e salário redigidos, inclusive o salário que o colaborador digita em algarismos (INC-06).

## 2026-08-12
- O assistente passa a receber a data e a hora atuais no início das instruções do modelo. Pedido do produto: responder perguntas que dependem do dia, como prazos de solicitação de férias.

## 2026-07-20
- Cache semântico de respostas no pgvector: perguntas parecidas reaproveitam uma resposta já gerada (similaridade mínima de 0,92). Objetivo: reduzir custo e tempo de resposta.

## 2026-07-01
- Cache exato de respostas: a mesma pergunta não chama o modelo de novo.

## 2026-06-10
- O RH de cada empresa publica e revoga documentos pelo painel (`/admin/documents`), com reindexação automática.

## 2026-05-15
- Traces enviados ao Jaeger com a pergunta, o prompt e a resposta, para facilitar o atendimento do suporte.

## 2026-05-02
- Lançamento do assistente para as duas primeiras empresas clientes: Padaria Estrela e Metalúrgica Boreal.
