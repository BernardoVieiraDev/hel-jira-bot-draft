# Benchmark de classificadores — 2026-12-13

- Fluxos: `config/fluxos.json` (12 tópicos, 95 amostras de treino)
- Teste: `dados/avaliacao/legado_teste.jsonl` (70 mensagens: 60 dentro do escopo, 10 fora do escopo, 0 com dois pedidos)
- Parâmetros: `config/classificacao.json` (ajustados só com treino e validação)
- Automações (para "disparo errado"): concluir_card, reprocessamento, virar_reporter
- Intervalos: bootstrap com 1000 reamostragens (IC 95%). Máquina: Linux x86_64, Python 3.10.12

## Tabela comparativa

| Método | F1-macro [IC 95%] | Acurácia | Top-3 | FAR [IC 95%] | FRR | Disparo errado | Multi (2 no top-3) | p50 / p95 (ms) | Treino (s) | % LLM |
|---|---|---|---|---|---|---|---|---|---|---|
| atual (referência) | 0.468 [0.306–0.570] | 36.7% | 85.0% | 0.0% [0.0%–0.0%] | 56.7% | 1.4% (1) | 0.0% | 3.1 / 8.9 | 0.00 | 0.0% |
| tfidf_logreg | 0.763 [0.621–0.848] | 71.7% | 93.3% | 30.0% [0.0%–62.5%] | 13.3% | 2.9% (2) | 0.0% | 1.5 / 2.0 | 0.57 | 0.0% |
| tfidf_svm | 0.755 [0.610–0.830] | 65.0% | 95.0% | 30.0% [0.0%–62.5%] | 30.0% | 2.9% (2) | 0.0% | 1.3 / 2.0 | 0.02 | 0.0% |
| bm25 | 0.564 [0.397–0.650] | 45.0% | 86.7% | 30.0% [0.0%–62.5%] | 50.0% | 2.9% (2) | 0.0% | 0.1 / 0.3 | 0.00 | 0.0% |
| knn | 0.665 [0.512–0.760] | 61.7% | 95.0% | 20.0% [0.0%–50.0%] | 16.7% | 1.4% (1) | 0.0% | 2.3 / 3.5 | 0.03 | 0.0% |
| hibrido H1 | 0.709 [0.569–0.801] | 65.0% | 95.0% | 30.0% [0.0%–62.5%] | 18.3% | 2.9% (2) | 0.0% | 1.6 / 2.3 | 0.04 | 0.0% |
| hibrido H2 | não avaliado (Ollama indisponível) | | | | | | | | | |
| llm | não avaliado (Ollama indisponível) | | | | | | | | | |

## Acerto por tipo de mensagem

fora_escopo = respondeu "Nenhuma das opções"; multi = escolheu um dos dois assuntos.

| Método | com_card | curta | erro_digitacao | fora_escopo | longa | parafrase | vizinho_confundivel |
|---|---|---|---|---|---|---|---|
| atual | 66.7% | 33.3% | 33.3% | 100.0% | 25.0% | 66.7% | 11.1% |
| tfidf_logreg | 58.3% | 91.7% | 75.0% | 70.0% | 83.3% | 100.0% | 33.3% |
| tfidf_svm | 50.0% | 83.3% | 75.0% | 70.0% | 75.0% | 100.0% | 22.2% |
| bm25 | 41.7% | 66.7% | 41.7% | 70.0% | 58.3% | 66.7% | 0.0% |
| knn | 66.7% | 83.3% | 66.7% | 80.0% | 66.7% | 66.7% | 11.1% |
| hibrido H1 | 66.7% | 75.0% | 50.0% | 70.0% | 91.7% | 100.0% | 22.2% |

## Escolha (critério 5.3)

nenhum método atende às restrições (eliminados: bm25, hibrido H1, knn, tfidf_logreg, tfidf_svm)


## Pares mais confundidos — todos os métodos

- **atual**: iac_travado→cancelado_automaticamente (1); reprocessamento→concluir_card (1); aprovacao_dba→acesso_sailpoint (1); aprovador_ferias→aprovador_sem_permissao (1)
- **tfidf_logreg**: aprovador_sem_permissao→aprovador_ferias (2); iac_travado→cancelado_automaticamente (1); concluir_card→reprocessamento (1); cancelado_automaticamente→iac_travado (1); reprocessamento→iac_travado (1)
- **tfidf_svm**: aprovador_sem_permissao→aprovador_ferias (2); concluir_card→reprocessamento (1)
- **bm25**: acesso_sailpoint→reprocessamento (1); reprocessamento→iac_travado (1); acesso_jira_gdu→aprovacao_dba (1)
- **knn**: aprovador_sem_permissao→aprovador_ferias (2); fluxo_gbd→iac_travado (2); iac_travado→aprovador_sem_permissao (1); concluir_card→reprocessamento (1); cancelado_automaticamente→iac_travado (1)
- **hibrido H1**: aprovador_sem_permissao→aprovador_ferias (2); iac_travado→cancelado_automaticamente (1); concluir_card→reprocessamento (1); cancelado_automaticamente→iac_travado (1); reprocessamento→iac_travado (1)
