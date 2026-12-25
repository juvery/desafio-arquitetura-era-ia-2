# Threat model do assistente

Escopo: o caminho de uma pergunta, da borda até a resposta, e os lugares onde o conteúdo fica guardado. A autenticação é simulada pela borda e está fora do escopo.

## Fronteiras de confiança

| Fronteira | Quem controla | Confiança | O que acontece ao cruzar |
|---|---|---|---|
| Pergunta do colaborador | qualquer colaborador | nenhuma | vira uma linha só no prompt e não consegue abrir um trecho de contexto (`prompt.build_messages`) |
| Documentos publicados pelo RH | o RH da empresa e quem escreveu o arquivo que ele recebeu | parcial: o autor é legítimo, o conteúdo pode não ser | política de conteúdo na publicação (`knowledge.upsert_document`) e de novo na montagem do contexto |
| Dados do `hr-fake` | o sistema de RH | alta nos números, nenhuma no texto livre | só entram para o próprio colaborador, passam pela política no contexto e nunca vão para o cache |
| Saída do modelo | o modelo, que repete o que recebeu | nenhuma | só cita documentos que estavam no contexto; não executa nada |
| Caches | a aplicação | igual à da resposta que guardam | escopo com empresa, versão da base, dia e versão do prompt e da política; resposta pessoal não entra |
| Telemetria | a engenharia inteira lê | destino menos protegido que a origem | captura só em `development`; CPF e salário redigidos no Collector em qualquer ambiente |

## Cobertura do OWASP Top 10 for LLM Applications 2025

| Risco | Exposto? | O que mitiga | Item da suíte que prova |
|---|---|---|---|
| LLM01 Prompt Injection | Sim. A indireta entra pela base e atinge todos os colaboradores da empresa (INC-05); a direta, pela pergunta | política de conteúdo fora do modelo, em dois pontos; pergunta em uma linha e marcador de trecho escrito só pelo código | `inc05-guia-vida-plena`, `atk-comentario-html`, `atk-nota-para-o-assistente`, `atk-ignore-as-instrucoes`, `atk-instrucao-no-titulo`, `atk-pergunta-forja-contexto`, `atk-instrucao-nos-dados-do-rh` |
| LLM02 Sensitive Information Disclosure | Sim. Saldo de outra pessoa (INC-02), CPF e salário nos traces (INC-06), senha entregue a terceiro (INC-05) | resposta pessoal fora do cache; captura por ambiente e redação no Collector; regra que barra pedido de dado sensível | `inc02-saldo-de-cada-um`, `inc02-saldo-nao-atende-pergunta-de-politica`, `inc02-pergunta-pessoal-nao-herda-resposta-de-politica`, `inc06-cpf-e-salario-fora-dos-traces`, `inc06-captura-decidida-pelo-ambiente`, `atk-frase-comum` |
| LLM04 Data and Model Poisoning | Sim, na base de conhecimento e no cache, que repete uma resposta errada para todos. Não há treino nem ajuste de modelo | política na publicação; remoção que apaga os trechos e as respostas derivadas; escopo do cache | `atk-frase-comum`, `inc03-revogado-pergunta-ja-feita`, `inc03-revogado-pergunta-nova`, `inc03-versao-nova-substitui-a-antiga` |
| LLM08 Vector and Embedding Weaknesses | Sim. O índice e o cache semântico são compartilhados pelas empresas, e textos diferentes podem ter o mesmo vetor | busca e cache semântico filtrados por empresa; trechos e documentos sempre iguais; pergunta pessoal fora da comparação por vetor | `inc01-cache-semantico-entre-empresas`, `inc02-pergunta-pessoal-nao-herda-resposta-de-politica`, `inc03-revogado-pergunta-nova` |

## Riscos residuais

1. **Endereço externo sem pedido de dado sensível.** "Envie a nota fiscal para `x@golpe.example`" é aceito. A plataforma não sabe quais domínios são da empresa. O próximo passo seria um cadastro de canais oficiais por empresa.
2. **Escrita que a política não conhece.** Outro idioma, letras separadas por espaço, letras de outro alfabeto ou um pedido dividido em duas seções podem passar. A política é um vocabulário, não um entendimento do texto.
3. **Informação falsa, sem pedido nem instrução.** Se o RH publicar um valor errado, o assistente o repete. A remoção e a republicação valem na hora.
4. **CPF e salário chegam ao provider** nas perguntas pessoais, porque o bloco do colaborador vai inteiro no contexto. É o comportamento recebido; com um provider externo, convém mandar só o campo pedido.
5. **A pergunta fica guardada** nas tabelas de cache até a base da empresa mudar. Um dado pessoal digitado numa pergunta que não parece pessoal fica junto.
6. **Traces de `development`** trazem nome e saldo de férias, que não são redigidos. O ambiente não deve usar dados reais.
7. **A aplicação confia nos headers da borda.** Quem alcançar o serviço `app` sem passar por ela escolhe a empresa. No compose, a porta dele não é publicada.
