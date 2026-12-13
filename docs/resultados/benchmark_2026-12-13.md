# Benchmark de classificadores — 2026-12-13

- Fluxos: `config/fluxos_itsm.json` (40 tópicos, 1223 amostras de treino)
- Teste: `dados/avaliacao/itsm_teste.jsonl` (400 mensagens: 320 dentro do escopo, 60 fora do escopo, 20 com dois pedidos)
- Parâmetros: `config/classificacao.json` (ajustados só com treino e validação)
- Automações (para "disparo errado"): concluir_card, reprocessamento, virar_reporter
- Intervalos: bootstrap com 1000 reamostragens (IC 95%). Máquina: Linux x86_64, Python 3.10.12

## Tabela comparativa

| Método | F1-macro [IC 95%] | Acurácia | Top-3 | FAR [IC 95%] | FRR | Disparo errado | Multi (2 no top-3) | p50 / p95 (ms) | Treino (s) | % LLM |
|---|---|---|---|---|---|---|---|---|---|---|
| atual (referência) | 0.689 [0.615–0.725] | 65.0% | 88.8% | 61.7% [50.0%–74.2%] | 14.1% | 1.5% (6) | 85.0% | 95.4 / 278.1 | 0.00 | 0.0% |
| tfidf_logreg | 0.740 [0.677–0.769] | 64.7% | 99.1% | 11.7% [4.1%–20.4%] | 30.3% | 0.5% (2) | 100.0% | 4.1 / 6.2 | 1.73 | 0.0% |
| tfidf_svm | 0.742 [0.677–0.771] | 63.7% | 98.4% | 15.0% [6.7%–25.0%] | 33.4% | 0.2% (1) | 100.0% | 5.2 / 7.5 | 0.50 | 0.0% |
| bm25 | 0.791 [0.735–0.821] | 71.6% | 96.2% | 15.0% [6.6%–24.6%] | 22.2% | 0.8% (3) | 100.0% | 0.3 / 0.6 | 0.04 | 0.0% |
| knn **(vencedor)** | 0.279 [0.210–0.311] | 18.4% | 96.2% | 3.3% [0.0%–8.6%] | 80.0% | 0.0% (0) | 100.0% | 4.3 / 5.7 | 0.12 | 0.0% |
| hibrido H1 | 0.744 [0.685–0.774] | 64.7% | 96.6% | 10.0% [3.4%–18.3%] | 31.9% | 0.5% (2) | 100.0% | 3.8 / 5.8 | 1.21 | 0.0% |
| hibrido H3 | 0.731 [0.671–0.757] | 61.9% | 98.1% | 13.3% [5.3%–22.4%] | 36.9% | 0.2% (1) | 100.0% | 5.0 / 7.1 | 0.59 | 0.0% |
| hibrido H2 | não avaliado (Ollama indisponível) | | | | | | | | | |
| llm | não avaliado (Ollama indisponível) | | | | | | | | | |

## Acerto por tipo de mensagem

fora_escopo = respondeu "Nenhuma das opções"; multi = escolheu um dos dois assuntos.

| Método | com_card | curta | erro_digitacao | fora_escopo | longa | multi | parafrase | vizinho_confundivel |
|---|---|---|---|---|---|---|---|---|
| atual | 62.5% | 82.5% | 82.5% | 38.3% | 42.5% | 100.0% | 60.0% | 66.7% |
| tfidf_logreg | 60.0% | 80.0% | 87.5% | 88.3% | 57.5% | 95.0% | 60.0% | 55.0% |
| tfidf_svm | 65.0% | 82.5% | 90.0% | 85.0% | 62.5% | 70.0% | 59.0% | 41.7% |
| bm25 | 75.0% | 67.5% | 70.0% | 85.0% | 82.5% | 70.0% | 74.0% | 61.7% |
| knn | 27.5% | 32.5% | 27.5% | 96.7% | 10.0% | 20.0% | 12.0% | 13.3% |
| hibrido H1 | 65.0% | 75.0% | 80.0% | 90.0% | 62.5% | 80.0% | 62.0% | 53.3% |
| hibrido H3 | 65.0% | 75.0% | 80.0% | 86.7% | 62.5% | 60.0% | 59.0% | 43.3% |

## Escolha (critério 5.3)

Eliminados por FAR > 5% ou disparo errado > 1%: bm25, hibrido H1, hibrido H3, tfidf_logreg, tfidf_svm. Maior F1-macro: knn (0.279). Empatados estatisticamente com ele (IC 95% se sobrepõem): knn. Desempate: menos LLM, depois menor latência p95, depois mais explicável -> knn.

## Pares mais confundidos — knn

| Esperado | Previsto | Vezes |
|---|---|---|
| problema_causa_raiz | base_conhecimento | 1 |
| acesso_jira_gdu | jira_projeto_board | 1 |
| transferir_fila | aprovacao_dba | 1 |
| auditoria_evidencias | acesso_privilegiado | 1 |
| reabrir_chamado | cancelado_automaticamente | 1 |

## Erros do vencedor (knn) — amostra de 10

| Mensagem | Tipo | Esperado | Previsto | Top-3 |
|---|---|---|---|---|
| posso mandar arquivos do cliente pelo meu e-mail pessoal se o projeto precisar? | vizinho_confundivel | politica_excecao | Nenhuma das opções | lgpd_dados_pessoais, politica_excecao, mudanca_abertura |
| acabou a licença do meu Photoshop | parafrase | licencas_software | Nenhuma das opções | licencas_software, acesso_jira_gdu, acesso_sailpoint |
| precisamos de uma investigação profunda sobre as falhas repetidas do servidor | parafrase | problema_causa_raiz | Nenhuma das opções | problema_causa_raiz, mudanca_abertura, acesso_jira_gdu |
| como descubro o responsável do produto para aprovar a demanda GBD? | parafrase | fluxo_gbd | Nenhuma das opções | fluxo_gbd, transferir_fila, cards_gms_gct |
| o gmss-88 nao anda | erro_digitacao | cards_gms_gct | Nenhuma das opções | cards_gms_gct, aprovacao_dba, sla_prazo |
| mudar quem aprova o SD-4590, o titular está afastado | com_card | aprovador_ferias | Nenhuma das opções | aprovador_ferias, lgpd_dados_pessoais, virar_reporter |
| o SD-6120 foi aberto pra me dar perfil no BI, era esse o formulário? | com_card | acesso_solicitacao | Nenhuma das opções | acesso_solicitacao, virar_reporter, sla_prazo |
| acordei com meu pedido marcado como cancelado, eu não fiz isso | parafrase | cancelado_automaticamente | Nenhuma das opções | cancelado_automaticamente, reabrir_chamado, segregacao_funcoes |
| remover os aceso do joão que mudou de area | erro_digitacao | acesso_revogacao | Nenhuma das opções | acesso_revogacao, jira_workflow_campos, segregacao_funcoes |
| Marcaram meu chamado como resolvido na sexta à noite, mas o acesso que pedi não funciona e o sistema continua dizendo que não tenho permissão; prefiro que o mesmo chamado volte a ser tratado do que abrir outro. | longa | reabrir_chamado | Nenhuma das opções | reabrir_chamado, transferir_fila, acesso_jira_gdu |

## Pares mais confundidos — todos os métodos

- **atual**: reabrir_chamado→concluir_card (3); acesso_revogacao→acesso_solicitacao (3); acesso_privilegiado→aprovacao_dba (2); jira_projeto_board→acesso_jira_gdu (2); cmdb_itens_configuracao→aprovacao_dba (2)
- **tfidf_logreg**: acesso_jira_gdu→jira_projeto_board (2); acesso_revogacao→acesso_solicitacao (2); politica_excecao→acesso_privilegiado (1); lgpd_dados_pessoais→fornecedores_terceiros (1); acesso_sailpoint→acesso_solicitacao (1)
- **tfidf_svm**: acesso_jira_gdu→jira_projeto_board (2); politica_excecao→acesso_privilegiado (1); politica_excecao→lgpd_dados_pessoais (1); acesso_revogacao→fornecedores_terceiros (1); problema_causa_raiz→base_conhecimento (1)
- **bm25**: acesso_revogacao→acesso_solicitacao (2); politica_excecao→acesso_privilegiado (1); incidente_abertura→politica_excecao (1); concluir_card→virar_reporter (1); fornecedores_terceiros→acesso_revogacao (1)
- **knn**: problema_causa_raiz→base_conhecimento (1); acesso_jira_gdu→jira_projeto_board (1); transferir_fila→aprovacao_dba (1); auditoria_evidencias→acesso_privilegiado (1); reabrir_chamado→cancelado_automaticamente (1)
- **hibrido H1**: acesso_revogacao→acesso_solicitacao (2); politica_excecao→acesso_privilegiado (1); lgpd_dados_pessoais→fornecedores_terceiros (1); acesso_sailpoint→acesso_solicitacao (1); mudanca_emergencial→mudanca_cab (1)
- **hibrido H3**: politica_excecao→acesso_privilegiado (1); acesso_revogacao→acesso_solicitacao (1); mudanca_emergencial→mudanca_cab (1); acesso_jira_gdu→jira_projeto_board (1)

## Análise (escrita depois da rodada; nada do ajuste foi mudado por causa dela)

**O critério literal escolhe o `knn`, mas ele não serve como padrão.** O limiar σ que a
validação escolheu para segurar FAR ≤ 5% rejeita quase tudo: o knn responde só 20% das
mensagens do escopo (FRR 80%). Todos os erros da amostra acima são rejeições em que o
tópico certo era o 1º candidato.

**Nenhum outro método segurou FAR ≤ 5% no teste (ficaram entre 10% e 15%).** Na validação,
todos ficaram exatamente no limite (2 de 40 mensagens fora do escopo). Com só 40 frases fora
do escopo, o limiar fica instável. As 60 do teste são "perto do domínio" e batem em palavras
dos tópicos: "sala" → `incidente_escalonamento` (sala de crise), "reunião"/"pauta" →
`mudanca_cab`, "política" → `politica_excecao`, "fornecedor" → `fornecedores_terceiros`,
"prazo"/"licença" → `sla_prazo`.

**Se a exigência de FAR for relaxada (decisão do usuário), o melhor é o `bm25`.** F1-macro
0,791 [0,735–0,821], top-3 96%, p95 0,6 ms, treino 0,04 s, e mostra o exemplo parecido. Ele
empata estatisticamente com `tfidf_logreg`, `tfidf_svm` e o híbrido (os ICs se sobrepõem) e
vence pelo desempate de latência. Disparo errado: 0,8% (3 mensagens).

**Hipóteses do plano:**
- *n-gramas de caracteres melhoram erro de digitação:* **confirmada.** svm 90%, logreg 87,5%;
  bm25 (só palavras) 70%.
- *BM25 melhora vizinho confundível e explicabilidade:* **em parte.** bm25 61,7% contra 55%
  (logreg) e 41,7% (svm), mas o `atual` (palavra-chave) fica com 66,7%. A explicabilidade
  se confirma.
- *O LLM melhora "multi" e paráfrase com pouco volume:* **não testada** (sem Ollama nesta
  máquina; ver "Como rodar o LLM").
- *O híbrido é o melhor:* **não confirmada sem LLM.** H1 (0,744) e H3 (0,731) ficaram abaixo
  do bm25 sozinho. A zona cinzenta na validação ficou em 14–15% das mensagens: é o volume
  máximo esperado de chamadas ao LLM no H2.

**A maior parte dos erros é rejeição.** No bm25, 77 dos 106 erros são "Nenhuma das opções"
dentro do escopo, e em 46 deles o tópico certo era o 1º candidato. O "Você quis dizer…?"
(top-3 em botões) recupera boa parte disso.

**Disparos errados do bm25:**
- "finalisa o card pra mim" → `virar_reporter`. Esse fluxo está em `modo: automatico`, então
  **dispararia sem confirmação**. Sugestão: passar `virar_reporter` para `perguntar` no
  `fluxos_itsm.json` (o bloco foi copiado igual ao antigo, como o plano mandava).
- "abri o SD-6788 para desativar o login do terceiro, já foi feito?" → `concluir_card` (modo
  admin: um administrador ainda precisaria aprovar).
- "a automação que envia para a integração precisa rodar também na edição" → `reprocessamento`
  (modo perguntar: a pessoa confirma antes).

### 10 erros comentados — bm25 (o recomendado na prática)

| Mensagem | Esperado | Previsto | Comentário |
|---|---|---|---|
| desfazer fechamento | reabrir_chamado | Nenhuma | Certo no 1º lugar; rejeitada pela nota mínima absoluta (mensagem curta, nota baixa). |
| em quais horários o time de infraestrutura aceita mudanças? | janela_congelamento | Nenhuma | Certo no 1º lugar; confiança 0,53, logo abaixo de τ = 0,534. Paráfrase sem "janela" ou "freeze". |
| A coordenadora… entrou em licença médica… | aprovador_ferias | Nenhuma | "licença" puxa `licencas_software`; na mensagem longa os termos se diluem. Certo no 1º lugar. |
| preciso de um kit para trabalhar de casa | equipamentos_hardware | Nenhuma | Nenhum exemplo curto fala em "kit"/"casa"; certo no 1º lugar. |
| onde fica a sala Amazonas? | (fora do escopo) | incidente_escalonamento | "sala" (de crise). Típica aceitação indevida perto do domínio. |
| o sistema caiu e o chamado está parado em prioridade baixa | incidente_escalonamento | incidente_abertura | "sistema caiu" é vocabulário de abertura; rótulo discutível (vizinho de propósito). |
| o card foi cancelado sozinho, dá pra reabrir? | cancelado + reabrir | Nenhuma | Os dois esperados no top-2: caso típico do U3 (dois pedidos). |
| a luz da sala está piscando | (fora do escopo) | incidente_escalonamento | De novo "sala". |
| Meu chamado sobre a impressora… fila de identidades… | transferir_fila | Nenhuma | Mensagem longa com vocabulário de vários tópicos; certo no 1º lugar. |
| admin no servidor | acesso_privilegiado | Nenhuma | Curta: nota absoluta abaixo do mínimo; certo no 1º lugar. |

### Custo do LLM

Não medido: o Ollama não estava acessível onde o benchmark rodou. Pela validação, o H2 chamaria o
LLM em no máximo cerca de 15% das mensagens (zona cinzenta). Para medir a latência real e a
qualidade, rode na máquina com o Ollama:
`python -m pytest -m ollama -s` e o comando do benchmark acima (o `llm` e o `hibrido H2` entram
sozinhos quando o servidor responde).
