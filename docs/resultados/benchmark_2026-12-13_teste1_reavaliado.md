# Benchmark de classificadores — 2026-12-13

- Fluxos: `config/fluxos_itsm.json` (40 tópicos, 1223 amostras de treino)
- Teste: `dados/avaliacao/itsm_teste.jsonl` (400 mensagens: 320 dentro do escopo, 60 fora do escopo, 20 com dois pedidos)
- Parâmetros: `config/classificacao.json` (ajustados só com treino e validação)
- Automações (para "disparo errado"): concluir_card, reprocessamento, virar_reporter
- Intervalos: bootstrap com 1000 reamostragens (IC 95%). Máquina: Linux x86_64, Python 3.10.12

## Tabela comparativa

| Método | F1-macro [IC 95%] | Acurácia | Top-3 | FAR [IC 95%] | FRR | Disparo errado | Multi (2 no top-3) | p50 / p95 (ms) | Treino (s) | % LLM |
|---|---|---|---|---|---|---|---|---|---|---|
| tfidf_logreg | 0.740 [0.677–0.769] | 64.7% | 99.1% | 11.7% [4.1%–20.4%] | 30.3% | 0.5% (2) | 100.0% | 3.6 / 5.2 | 1.67 | 0.0% |
| bm25 | 0.791 [0.735–0.821] | 71.6% | 96.2% | 15.0% [6.6%–24.6%] | 22.2% | 0.8% (3) | 100.0% | 0.3 / 0.5 | 0.04 | 0.0% |
| hibrido | 0.782 [0.725–0.812] | 68.8% | 98.8% | 10.0% [3.0%–18.9%] | 28.1% | 0.5% (2) | 100.0% | 7.5 / 10.4 | 1.56 | 0.0% |
| hibrido + LLM | não avaliado (Ollama indisponível) | | | | | | | | | |

## Acerto por tipo de mensagem

fora_escopo = respondeu "Nenhuma das opções"; multi = escolheu um dos dois assuntos.

| Método | com_card | curta | erro_digitacao | fora_escopo | longa | multi | parafrase | vizinho_confundivel |
|---|---|---|---|---|---|---|---|---|
| tfidf_logreg | 60.0% | 80.0% | 87.5% | 88.3% | 57.5% | 95.0% | 60.0% | 55.0% |
| bm25 | 75.0% | 67.5% | 70.0% | 85.0% | 82.5% | 70.0% | 74.0% | 61.7% |
| hibrido | 77.5% | 80.0% | 85.0% | 90.0% | 65.0% | 95.0% | 64.0% | 55.0% |

## Escolha (critério 5.3)

nenhum método atende às restrições (eliminados: bm25, hibrido, tfidf_logreg)


## Pares mais confundidos — todos os métodos

- **tfidf_logreg**: acesso_jira_gdu→jira_projeto_board (2); acesso_revogacao→acesso_solicitacao (2); politica_excecao→acesso_privilegiado (1); lgpd_dados_pessoais→fornecedores_terceiros (1); acesso_sailpoint→acesso_solicitacao (1)
- **bm25**: acesso_revogacao→acesso_solicitacao (2); politica_excecao→acesso_privilegiado (1); incidente_abertura→politica_excecao (1); concluir_card→virar_reporter (1); fornecedores_terceiros→acesso_revogacao (1)
- **hibrido**: acesso_jira_gdu→jira_projeto_board (2); politica_excecao→acesso_privilegiado (1); politica_excecao→lgpd_dados_pessoais (1); aprovador_sem_permissao→aprovador_ferias (1); acesso_revogacao→acesso_solicitacao (1)
