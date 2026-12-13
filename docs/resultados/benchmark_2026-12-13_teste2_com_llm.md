# Benchmark de classificadores — 2026-12-13

- Fluxos: `config\fluxos_itsm.json` (40 tópicos, 1223 amostras de treino)
- Teste: `dados\avaliacao\itsm_teste2.jsonl` (210 mensagens: 160 dentro do escopo, 40 fora do escopo, 10 com dois pedidos)
- Parâmetros: `config/classificacao.json` (ajustados só com treino e validação)
- Automações (para "disparo errado"): concluir_card, reprocessamento, virar_reporter
- Intervalos: bootstrap com 1000 reamostragens (IC 95%). Máquina: Windows AMD64, Python 3.13.1

## Tabela comparativa

| Método | F1-macro [IC 95%] | Acurácia | Top-3 | FAR [IC 95%] | FRR | Disparo errado | Multi (2 no top-3) | p50 / p95 (ms) | Treino (s) | % LLM |
|---|---|---|---|---|---|---|---|---|---|---|
| bm25 | 0.787 [0.688–0.828] | 71.9% | 94.4% | 12.5% [3.0%–23.3%] | 21.9% | 1.0% (2) | 100.0% | 0.3 / 0.4 | 0.04 | 0.0% |
| bm25 + LLM | 0.791 [0.692–0.832] | 73.1% | 94.4% | 12.5% [3.0%–23.3%] | 19.4% | 1.0% (2) | 100.0% | 0.5 / 17918.4 | 0.04 | 10.5% |
| hibrido | 0.714 [0.609–0.755] | 64.4% | 96.9% | 5.0% [0.0%–12.8%] | 29.4% | 1.0% (2) | 100.0% | 9.3 / 12.2 | 4.45 | 0.0% |
| hibrido + LLM **(vencedor)** | 0.846 [0.762–0.886] | 81.9% | 96.9% | 5.0% [0.0%–12.8%] | 8.8% | 1.0% (2) | 100.0% | 15.1 / 19509.0 | 1.97 | 18.1% |

## Acerto por tipo de mensagem

fora_escopo = respondeu "Nenhuma das opções"; multi = escolheu um dos dois assuntos.

| Método | com_card | curta | erro_digitacao | fora_escopo | longa | multi | parafrase | vizinho_confundivel |
|---|---|---|---|---|---|---|---|---|
| bm25 | 77.8% | 85.7% | 66.7% | 87.5% | 0.0% | 60.0% | 75.0% | 53.6% |
| bm25 + LLM | 80.6% | 85.7% | 66.7% | 87.5% | 0.0% | 60.0% | 77.5% | 53.6% |
| hibrido | 66.7% | 78.6% | 74.1% | 95.0% | 0.0% | 90.0% | 65.0% | 39.3% |
| hibrido + LLM | 80.6% | 85.7% | 88.9% | 95.0% | 100.0% | 100.0% | 90.0% | 60.7% |

## Escolha (critério 5.3)

Eliminados por FAR > 5% ou disparo errado > 1%: bm25, bm25 + LLM. Maior F1-macro: hibrido + LLM (0.846). Empatados estatisticamente com ele (IC 95% se sobrepõem): hibrido + LLM. Desempate: menos LLM, depois menor latência p95, depois mais explicável -> hibrido + LLM.

## Pares mais confundidos — hibrido + LLM

| Esperado | Previsto | Vezes |
|---|---|---|
| risco_ti | politica_excecao | 1 |
| acesso_solicitacao | acesso_jira_gdu | 1 |
| acesso_solicitacao | acesso_privilegiado | 1 |
| reprocessamento | card_travado | 1 |
| segregacao_funcoes | auditoria_evidencias | 1 |
| card_travado | reprocessamento | 1 |
| incidente_escalonamento | incidente_abertura | 1 |
| mudanca_abertura | risco_ti | 1 |
| mudanca_cab | janela_congelamento | 1 |
| reabrir_chamado | concluir_card | 1 |

## Erros do vencedor (hibrido + LLM) — amostra de 10

| Mensagem | Tipo | Esperado | Previsto | Top-3 |
|---|---|---|---|---|
| a planilha de escala do plantão de vendas foi atualizada? | fora_escopo | nenhum | incidente_escalonamento | incidente_escalonamento, incidente_abertura, mudanca_cab |
| o storage antigo perde garantia mês que vem, onde formalizo isso como ameaça? | parafrase | risco_ti | Nenhuma das opções | base_conhecimento, acesso_revogacao, licencas_software |
| queria que ninguém conseguisse abrir chamado sem informar o centro de custo | parafrase | jira_workflow_campos | Nenhuma das opções | reabrir_chamado, sla_prazo, transferir_fila |
| mandaram meu tíquete pro N1 erado, era pro time de infra | erro_digitacao | transferir_fila | Nenhuma das opções | transferir_fila, jira_projeto_board, acesso_solicitacao |
| não quero reprocessar nada, só que o card mude de etapa | vizinho_confundivel | card_travado | reprocessamento | reprocessamento, card_travado, virar_reporter |
| o auditor quer ver como tratamos quem tem cadastrar e aprovar ao mesmo tempo | vizinho_confundivel | segregacao_funcoes | auditoria_evidencias | auditoria_evidencias, segregacao_funcoes, sla_prazo |
| não quero pedir perfil novo, quero que tirem um perfil que ninguém mais usa | vizinho_confundivel | acesso_revogacao | acesso_solicitacao | acesso_solicitacao, equipamentos_hardware, acesso_sailpoint |
| não preciso de admin, só quero ver os relatórios do servidor de BI | vizinho_confundivel | acesso_solicitacao | acesso_privilegiado | acesso_privilegiado, jira_relatorios_dashboards, acesso_solicitacao |
| desbloquear acesso a um site pelo proxy | curta | politica_excecao | senha_desbloqueio | senha_desbloqueio, politica_excecao, acesso_jira_gdu |
| não quero abrir mais um incidente, quero que descubram por que cai sempre | vizinho_confundivel | problema_causa_raiz | incidente_abertura | incidente_abertura, problema_causa_raiz, reabrir_chamado |

## Pares mais confundidos — todos os métodos

- **bm25**: acesso_sailpoint→card_travado (1); acesso_solicitacao→acesso_jira_gdu (1); card_travado→reprocessamento (1); incidente_escalonamento→incidente_abertura (1); jira_workflow_campos→card_travado (1)
- **bm25 + LLM**: fluxo_gbd→aprovador_ferias (1); acesso_sailpoint→card_travado (1); acesso_solicitacao→acesso_jira_gdu (1); card_travado→reprocessamento (1); incidente_escalonamento→incidente_abertura (1)
- **hibrido**: risco_ti→politica_excecao (1); acesso_solicitacao→acesso_jira_gdu (1); acesso_solicitacao→acesso_privilegiado (1); segregacao_funcoes→auditoria_evidencias (1); card_travado→reprocessamento (1)
- **hibrido + LLM**: risco_ti→politica_excecao (1); acesso_solicitacao→acesso_jira_gdu (1); acesso_solicitacao→acesso_privilegiado (1); reprocessamento→card_travado (1); segregacao_funcoes→auditoria_evidencias (1)
