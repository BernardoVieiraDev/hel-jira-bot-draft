# Benchmark de classificadores — 2026-12-13

- Fluxos: `config/fluxos_itsm.json` (40 tópicos, 1223 amostras de treino)
- Teste: `dados/avaliacao/itsm_teste2.jsonl` (210 mensagens: 160 dentro do escopo, 40 fora do escopo, 10 com dois pedidos)
- Parâmetros: `config/classificacao.json` (ajustados só com treino e validação)
- Automações (para "disparo errado"): concluir_card, reprocessamento, virar_reporter
- Intervalos: bootstrap com 1000 reamostragens (IC 95%). Máquina: Linux x86_64, Python 3.10.12

## Tabela comparativa

| Método | F1-macro [IC 95%] | Acurácia | Top-3 | FAR [IC 95%] | FRR | Disparo errado | Multi (2 no top-3) | p50 / p95 (ms) | Treino (s) | % LLM |
|---|---|---|---|---|---|---|---|---|---|---|
| atual (referência) | 0.680 [0.557–0.727] | 63.1% | 86.9% | 52.5% [37.1%–67.7%] | 15.0% | 1.0% (2) | 70.0% | 80.3 / 133.9 | 0.00 | 0.0% |
| tfidf_logreg **(vencedor)** | 0.685 [0.574–0.724] | 58.8% | 95.0% | 5.0% [0.0%–13.5%] | 36.9% | 0.5% (1) | 100.0% | 3.6 / 5.4 | 1.59 | 0.0% |
| tfidf_svm | 0.709 [0.598–0.750] | 62.5% | 94.4% | 12.5% [2.9%–23.1%] | 31.2% | 1.0% (2) | 100.0% | 4.2 / 5.8 | 0.42 | 0.0% |
| bm25 | 0.787 [0.688–0.828] | 71.9% | 94.4% | 12.5% [3.0%–23.3%] | 21.9% | 1.0% (2) | 100.0% | 0.3 / 0.5 | 0.04 | 0.0% |
| knn | 0.271 [0.180–0.310] | 19.4% | 97.5% | 2.5% [0.0%–8.3%] | 78.8% | 0.0% (0) | 80.0% | 3.8 / 5.0 | 0.11 | 0.0% |
| hibrido | 0.714 [0.609–0.755] | 64.4% | 96.9% | 5.0% [0.0%–12.8%] | 29.4% | 1.0% (2) | 100.0% | 7.4 / 10.8 | 1.57 | 0.0% |
| hibrido + LLM | não avaliado (Ollama indisponível) | | | | | | | | | |
| llm | não avaliado (Ollama indisponível) | | | | | | | | | |

## Acerto por tipo de mensagem

fora_escopo = respondeu "Nenhuma das opções"; multi = escolheu um dos dois assuntos.

| Método | com_card | curta | erro_digitacao | fora_escopo | longa | multi | parafrase | vizinho_confundivel |
|---|---|---|---|---|---|---|---|---|
| atual | 69.4% | 71.4% | 63.0% | 47.5% | 0.0% | 80.0% | 62.5% | 50.0% |
| tfidf_logreg | 58.3% | 75.0% | 70.4% | 95.0% | 0.0% | 100.0% | 60.0% | 32.1% |
| tfidf_svm | 66.7% | 75.0% | 77.8% | 87.5% | 0.0% | 90.0% | 65.0% | 28.6% |
| bm25 | 77.8% | 85.7% | 66.7% | 87.5% | 0.0% | 60.0% | 75.0% | 53.6% |
| knn | 19.4% | 53.6% | 14.8% | 97.5% | 0.0% | 20.0% | 10.0% | 3.6% |
| hibrido | 66.7% | 78.6% | 74.1% | 95.0% | 0.0% | 90.0% | 65.0% | 39.3% |

## Escolha (critério 5.3)

Eliminados por FAR > 5% ou disparo errado > 1%: bm25, tfidf_svm. Maior F1-macro: hibrido (0.714). Empatados estatisticamente com ele (IC 95% se sobrepõem): hibrido, tfidf_logreg. Desempate: menos LLM, depois menor latência p95, depois mais explicável -> tfidf_logreg.

## Pares mais confundidos — tfidf_logreg

| Esperado | Previsto | Vezes |
|---|---|---|
| risco_ti | politica_excecao | 1 |
| acesso_solicitacao | acesso_jira_gdu | 1 |
| aprovador_sem_permissao | aprovador_ferias | 1 |
| acesso_solicitacao | acesso_privilegiado | 1 |
| segregacao_funcoes | auditoria_evidencias | 1 |
| card_travado | reprocessamento | 1 |
| mudanca_emergencial | janela_congelamento | 1 |

## Erros do vencedor (tfidf_logreg) — amostra de 10

| Mensagem | Tipo | Esperado | Previsto | Top-3 |
|---|---|---|---|---|
| quem está atendendo meu pedido é o time de banco, mas o assunto é de rede | parafrase | transferir_fila | Nenhuma das opções | transferir_fila, aprovacao_dba, acesso_sailpoint |
| a exceção aprovada gera um risco, onde formalizo? | vizinho_confundivel | risco_ti | politica_excecao | politica_excecao, risco_ti, mudanca_cab |
| precisamos de uma ponte com os gestores agora | curta | incidente_escalonamento | Nenhuma das opções | incidente_escalonamento, mudanca_emergencial, problema_causa_raiz |
| como formalizo a alteração do servidor de arquivos marcada para o mês que vem? | parafrase | mudanca_abertura | Nenhuma das opções | cmdb_itens_configuracao, mudanca_abertura, politica_excecao |
| como ninguém aprovou a tempo, o robô matou meu pedido | vizinho_confundivel | cancelado_automaticamente | Nenhuma das opções | sla_prazo, acesso_sailpoint, aprovacao_dba |
| grant no Postgres de homologação | curta | aprovacao_dba | Nenhuma das opções | aprovacao_dba, lgpd_dados_pessoais, jira_workflow_campos |
| meu tecaldo não digita algumas letras | erro_digitacao | equipamentos_hardware | Nenhuma das opções | equipamentos_hardware, card_travado, senha_desbloqueio |
| aprovador sem acesso ao card | curta | aprovador_sem_permissao | aprovador_ferias | aprovador_ferias, aprovador_sem_permissao, acesso_revogacao |
| o RISK-70 precisa de novo prazo no plano de ação | com_card | risco_ti | Nenhuma das opções | risco_ti, sla_prazo, problema_causa_raiz |
| o bug está corrompendo pedidos, a correção precisa subir esta noite sem esperar quinta | parafrase | mudanca_emergencial | Nenhuma das opções | mudanca_emergencial, problema_causa_raiz, incidente_escalonamento |

## Pares mais confundidos — todos os métodos

- **atual**: incidente_abertura→base_conhecimento (2); acesso_solicitacao→acesso_jira_gdu (1); segregacao_funcoes→acesso_recertificacao (1); aprovador_sem_permissao→acesso_jira_gdu (1); concluir_card→sla_prazo (1)
- **tfidf_logreg**: risco_ti→politica_excecao (1); acesso_solicitacao→acesso_jira_gdu (1); aprovador_sem_permissao→aprovador_ferias (1); acesso_solicitacao→acesso_privilegiado (1); segregacao_funcoes→auditoria_evidencias (1)
- **tfidf_svm**: risco_ti→politica_excecao (1); acesso_solicitacao→acesso_jira_gdu (1); acesso_solicitacao→acesso_privilegiado (1); segregacao_funcoes→auditoria_evidencias (1); card_travado→reprocessamento (1)
- **bm25**: acesso_sailpoint→card_travado (1); acesso_solicitacao→acesso_jira_gdu (1); card_travado→reprocessamento (1); incidente_escalonamento→incidente_abertura (1); jira_workflow_campos→card_travado (1)
- **knn**: risco_ti→politica_excecao (1); acesso_solicitacao→acesso_jira_gdu (1); problema_causa_raiz→incidente_abertura (1)
- **hibrido**: risco_ti→politica_excecao (1); acesso_solicitacao→acesso_jira_gdu (1); acesso_solicitacao→acesso_privilegiado (1); segregacao_funcoes→auditoria_evidencias (1); card_travado→reprocessamento (1)
