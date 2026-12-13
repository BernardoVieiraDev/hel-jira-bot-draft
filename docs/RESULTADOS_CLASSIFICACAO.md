# Resultado do teste de classificação — 13/12/2026

Comparação das estratégias de classificação do HelpJira no arquivo de 40 tópicos
(`config/fluxos_itsm.json`). Este documento junta os números, a explicação de cada método e a
decisão tomada. Os relatórios gerados automaticamente (e os números brutos em JSON) estão em
`docs/resultados/benchmark_2026-12-13.md` / `.json` e `..._legado.md` / `.json`.

**Decisão atual (rodada 3):** o bot roda com **`hibrido` + LLM** (`gemma4:12b` no Ollama) e
`config/fluxos_itsm.json`, definidos em `config/bot.json`. É o melhor resultado medido: F1 0,846,
FAR 5% e FRR 8,8% no teste novo. (Na rodada 1 a decisão tinha sido o `bm25`; ver as seções abaixo.)

## 1. Como o teste foi feito

- **Treino:** 1223 amostras de 40 tópicos (exemplos, palavras-chave, título e descrição de cada tópico).
- **Validação** (`dados/avaliacao/itsm_validacao.jsonl`, 250 frases): usada só para escolher limiares.
- **Teste** (`dados/avaliacao/itsm_teste.jsonl`): 400 frases — 320 dentro do escopo, 60 fora do
  escopo (inclusive "perto do domínio", como "qual o ramal do RH?") e 20 com dois pedidos.
  Usado **uma vez por método**, no fim. Nenhuma frase de teste repete (ou quase repete) o treino.
- **Hiperparâmetros:** validação cruzada de 5 dobras só no treino (F1-macro).
- **Limiares de rejeição** ("Nenhuma das opções"): escolhidos na validação, maximizando F1-macro com
  FAR ≤ 5% e disparo errado ≤ 1%.
- **Intervalos de confiança:** bootstrap com 1000 reamostragens (IC 95%).
- **Ollama:** não estava acessível na máquina do teste; `llm` e `hibrido H2` (com LLM) ficaram sem avaliação.
- **Máquina:** Linux x86_64, Python 3.10.12. Latências em outra máquina serão diferentes.

### O que cada métrica quer dizer

| Métrica | Significado |
|---|---|
| F1-macro | Nota de acerto de 0 a 1, dando o mesmo peso a todos os tópicos (só mensagens do escopo). |
| Acurácia | % das mensagens do escopo com o tópico certo. |
| Top-3 | % das mensagens do escopo em que o tópico certo está entre os 3 primeiros (base do "Você quis dizer…?"). |
| FAR | % das mensagens **fora do escopo** que o bot classificou como algum tópico (responder besteira). |
| FRR | % das mensagens **do escopo** respondidas com "Nenhuma das opções" (não ajudar). |
| Disparo errado | % de mensagens classificadas num tópico **com automação** que não é o certo — a mais grave. |
| Multi | Mensagens com dois pedidos: os dois no top-3 / o escolhido é um dos dois. |

## 2. Os métodos

| Método | Como funciona |
|---|---|
| **atual** | Algoritmo original: palavra-chave por trecho (vence a mais longa); se nada bater, compara com os exemplos (Jaccard + difflib, limiar 0,35). Linha de base, não muda. |
| **tfidf_logreg** | Transforma a mensagem em números (TF-IDF de palavras e de pedaços de 3 a 5 letras) e uma regressão logística dá a probabilidade de cada tópico. |
| **tfidf_svm** | Mesma representação, com SVM linear (opção calibrada para dar probabilidades). |
| **bm25** | Busca, como um buscador, o exemplo mais parecido (BM25 Okapi, implementado no projeto); a nota do tópico vem dos seus melhores exemplos. Mostra o exemplo que bateu. |
| **knn** | Vota entre os exemplos mais parecidos (vizinhos mais próximos, cosseno sobre o TF-IDF). |
| **hibrido** | Junta `tfidf_logreg` (ou SVM, na variante H3) com `bm25`. Responde se os dois concordam com nota alta; na dúvida, usa o LLM (H2) ou mostra "Você quis dizer…?" (H1). |
| **llm** | Só o LLM decide (para comparação). |

### Parâmetros escolhidos (sem olhar o teste)

| Método | Parâmetros escolhidos | F1 na validação cruzada (treino) | Na validação: F1 / FAR / FRR / disparo |
|---|---|---|---|
| tfidf_logreg | `{"C": 1, "visoes": "palavras+caracteres", "tau": 0.1293}` | 0.800 | 0.804 / 5.0% / 22.5% / 0.8% |
| tfidf_svm | `{"C": 0.5, "visoes": "caracteres", "calibrado": true, "tau": 0.4667}` | 0.803 | 0.840 / 5.0% / 21.0% / 0.0% |
| bm25 | `{"k1": 2.0, "b": 0.75, "agregacao": "soma_top3", "tau": 0.5342, "minimo": 17.2}` | 0.739 | 0.831 / 5.0% / 21.5% / 0.0% |
| knn | `{"k": 7, "visoes": "palavras+caracteres", "sigma": 0.5939}` | 0.769 | 0.291 / 5.0% / 78.0% / 0.0% |
| hibrido H1 | `{"modelo_a": "tfidf_logreg", "w": 0.3, "fusao": "prob_bm25", "tau_alto": 0.7345, "tau_baixo": 0.7232}` | — | 0.813 / 5.0% / 25.5% / 0.0% (zona cinzenta 14.4%) |
| hibrido H3 | `{"modelo_a": "tfidf_svm", "w": 0.5, "fusao": "prob_bm25", "tau_alto": 0.7165, "tau_baixo": 0.6594}` | — | 0.826 / 5.0% / 24.5% / 0.0% (zona cinzenta 14.8%) |

## 3. Resultado no teste

| Método | F1-macro [IC 95%] | Acurácia | Top-3 | FAR [IC 95%] | FRR | Disparo errado | Multi (2 no top-3) | Multi (acertou 1) | p50 / p95 | Treino |
|---|---|---|---|---|---|---|---|---|---|---|
| atual | 0.689 [0.615–0.725] | 65.0% | 88.8% | 61.7% [50.0%–74.2%] | 14.1% | 1.5% (6) | 85.0% | 100.0% | 95.4 / 278.1 ms | 0.00 s |
| tfidf_logreg | 0.740 [0.677–0.769] | 64.7% | 99.1% | 11.7% [4.1%–20.4%] | 30.3% | 0.5% (2) | 100.0% | 95.0% | 4.1 / 6.2 ms | 1.73 s |
| tfidf_svm | 0.742 [0.677–0.771] | 63.7% | 98.4% | 15.0% [6.7%–25.0%] | 33.4% | 0.2% (1) | 100.0% | 70.0% | 5.2 / 7.5 ms | 0.50 s |
| bm25 | 0.791 [0.735–0.821] | 71.6% | 96.2% | 15.0% [6.6%–24.6%] | 22.2% | 0.8% (3) | 100.0% | 70.0% | 0.3 / 0.6 ms | 0.04 s |
| knn | 0.279 [0.210–0.311] | 18.4% | 96.2% | 3.3% [0.0%–8.6%] | 80.0% | 0.0% (0) | 100.0% | 20.0% | 4.3 / 5.7 ms | 0.12 s |
| hibrido H1 | 0.744 [0.685–0.774] | 64.7% | 96.6% | 10.0% [3.4%–18.3%] | 31.9% | 0.5% (2) | 100.0% | 80.0% | 3.8 / 5.8 ms | 1.21 s |
| hibrido H3 | 0.731 [0.671–0.757] | 61.9% | 98.1% | 13.3% [5.3%–22.4%] | 36.9% | 0.2% (1) | 100.0% | 60.0% | 5.0 / 7.1 ms | 0.59 s |
| hibrido H2 | não avaliado (Ollama indisponível) | | | | | | | | | |
| llm | não avaliado (Ollama indisponível) | | | | | | | | | |

Automações consideradas no "disparo errado": concluir_card, reprocessamento, virar_reporter.

### Acerto por tipo de mensagem

`fora_escopo` = respondeu "Nenhuma das opções"; `multi` = escolheu um dos dois assuntos.

| Método | parafrase | curta | longa | erro_digitacao | com_card | vizinho_confundivel | fora_escopo | multi |
|---|---|---|---|---|---|---|---|---|
| atual | 60.0% | 82.5% | 42.5% | 82.5% | 62.5% | 66.7% | 38.3% | 100.0% |
| tfidf_logreg | 60.0% | 80.0% | 57.5% | 87.5% | 60.0% | 55.0% | 88.3% | 95.0% |
| tfidf_svm | 59.0% | 82.5% | 62.5% | 90.0% | 65.0% | 41.7% | 85.0% | 70.0% |
| bm25 | 74.0% | 67.5% | 82.5% | 70.0% | 75.0% | 61.7% | 85.0% | 70.0% |
| knn | 12.0% | 32.5% | 10.0% | 27.5% | 27.5% | 13.3% | 96.7% | 20.0% |
| hibrido H1 | 62.0% | 75.0% | 62.5% | 80.0% | 65.0% | 53.3% | 90.0% | 80.0% |
| hibrido H3 | 59.0% | 75.0% | 62.5% | 80.0% | 65.0% | 43.3% | 86.7% | 60.0% |

### Pares mais confundidos (esperado → previsto)

- **atual**: `reabrir_chamado` → `concluir_card` (3); `acesso_revogacao` → `acesso_solicitacao` (3); `acesso_privilegiado` → `aprovacao_dba` (2); `jira_projeto_board` → `acesso_jira_gdu` (2); `cmdb_itens_configuracao` → `aprovacao_dba` (2); `acesso_jira_gdu` → `aprovacao_dba` (1); `equipamentos_hardware` → `aprovador_ferias` (1); `mudanca_cab` → `auditoria_evidencias` (1); `jira_relatorios_dashboards` → `acesso_jira_gdu` (1); `aprovador_ferias` → `politica_excecao` (1)
- **tfidf_logreg**: `acesso_jira_gdu` → `jira_projeto_board` (2); `acesso_revogacao` → `acesso_solicitacao` (2); `politica_excecao` → `acesso_privilegiado` (1); `lgpd_dados_pessoais` → `fornecedores_terceiros` (1); `acesso_sailpoint` → `acesso_solicitacao` (1); `aprovador_sem_permissao` → `aprovador_ferias` (1); `cancelado_automaticamente` → `card_travado` (1); `aprovador_ferias` → `licencas_software` (1); `mudanca_emergencial` → `mudanca_cab` (1); `cards_gms_gct` → `card_travado` (1)
- **tfidf_svm**: `acesso_jira_gdu` → `jira_projeto_board` (2); `politica_excecao` → `acesso_privilegiado` (1); `politica_excecao` → `lgpd_dados_pessoais` (1); `acesso_revogacao` → `fornecedores_terceiros` (1); `problema_causa_raiz` → `base_conhecimento` (1); `mudanca_emergencial` → `mudanca_cab` (1); `acesso_revogacao` → `acesso_privilegiado` (1); `concluir_card` → `sla_prazo` (1)
- **bm25**: `acesso_revogacao` → `acesso_solicitacao` (2); `politica_excecao` → `acesso_privilegiado` (1); `incidente_abertura` → `politica_excecao` (1); `concluir_card` → `virar_reporter` (1); `fornecedores_terceiros` → `acesso_revogacao` (1); `acesso_revogacao` → `concluir_card` (1); `card_travado` → `aprovacao_dba` (1); `incidente_escalonamento` → `incidente_abertura` (1); `janela_congelamento` → `mudanca_abertura` (1); `mudanca_emergencial` → `mudanca_cab` (1)
- **knn**: `problema_causa_raiz` → `base_conhecimento` (1); `acesso_jira_gdu` → `jira_projeto_board` (1); `transferir_fila` → `aprovacao_dba` (1); `auditoria_evidencias` → `acesso_privilegiado` (1); `reabrir_chamado` → `cancelado_automaticamente` (1)
- **hibrido H1**: `acesso_revogacao` → `acesso_solicitacao` (2); `politica_excecao` → `acesso_privilegiado` (1); `lgpd_dados_pessoais` → `fornecedores_terceiros` (1); `acesso_sailpoint` → `acesso_solicitacao` (1); `mudanca_emergencial` → `mudanca_cab` (1); `cards_gms_gct` → `card_travado` (1); `acesso_jira_gdu` → `jira_projeto_board` (1); `jira_workflow_campos` → `reprocessamento` (1); `fornecedores_terceiros` → `sla_prazo` (1); `acesso_privilegiado` → `acesso_solicitacao` (1)
- **hibrido H3**: `politica_excecao` → `acesso_privilegiado` (1); `acesso_revogacao` → `acesso_solicitacao` (1); `mudanca_emergencial` → `mudanca_cab` (1); `acesso_jira_gdu` → `jira_projeto_board` (1)

## 4. Análise

1. **Critério do plano (eliminar FAR > 5% ou disparo > 1%, depois maior F1):** só o `knn` sobra, mas
   ele responde apenas 20% das mensagens do escopo (FRR 80%) — não é utilizável.
2. **Nenhum método útil segurou FAR ≤ 5% no teste** (10% a 15%). Na validação todos ficaram no limite
   exato (2 de 40 frases fora do escopo): poucos exemplos fora do escopo para calibrar. As do teste
   batem em palavras dos tópicos: "sala" → `incidente_escalonamento` (sala de crise), "reunião"/"pauta"
   → `mudanca_cab`, "política" → `politica_excecao`, "fornecedor" → `fornecedores_terceiros`.
3. **Melhor desempenho: `bm25`** — maior F1 (0,791), mais rápido (p95 0,6 ms, treino 0,04 s) e
   explicável. Empata estatisticamente com `tfidf_logreg`, `tfidf_svm` e híbrido; ganha no desempate.
4. **A maioria dos erros é rejeição.** No `bm25`, 77 dos 106 erros são "Nenhuma das opções" dentro do
   escopo, e em 46 deles o tópico certo era o 1º candidato — o "Você quis dizer…?" recupera boa parte.
5. **Hipóteses do plano:** pedaços de palavras ajudam em erro de digitação (**confirmada**: SVM 90%,
   LR 87,5% × BM25 70%); BM25 ajuda em vizinho confundível e explicação (**em parte**: 61,7% × LR 55% e
   SVM 41,7%, mas o `atual` fez 66,7%); LLM ajuda em paráfrase e multi (**não testada**); híbrido é o
   melhor (**não confirmada sem LLM**: H1 0,744 e H3 0,731 < bm25 0,791).

### Disparos errados do `bm25` (3 de 400)

| Mensagem | Esperado | Previsto | Modo da automação | Risco |
|---|---|---|---|---|
| finalisa o card pra mim | concluir_card | virar_reporter | **automatico** | dispara sem confirmação |
| abri o SD-6788 para desativar o login do terceiro, já foi feito? | acesso_revogacao | concluir_card | admin | um admin ainda aprova |
| a automação que envia para a integração precisa rodar também na edição | jira_workflow_campos | reprocessamento | perguntar | a pessoa confirma |

**Recomendação pendente:** passar `virar_reporter` para `"modo": "perguntar"` no `config/fluxos_itsm.json`.

### 10 erros comentados do `bm25`

| Mensagem | Esperado | Previsto | Comentário |
|---|---|---|---|
| desfazer fechamento | reabrir_chamado | Nenhuma | Certo em 1º; mensagem curta, nota abaixo do mínimo absoluto. |
| em quais horários o time de infraestrutura aceita mudanças? | janela_congelamento | Nenhuma | Certo em 1º; confiança 0,53, por pouco abaixo de τ = 0,534. |
| A coordenadora… entrou em licença médica… | aprovador_ferias | Nenhuma | "licença" puxa `licencas_software`; termos diluídos na mensagem longa. |
| preciso de um kit para trabalhar de casa | equipamentos_hardware | Nenhuma | Nenhum exemplo fala em "kit"/"casa"; certo em 1º. |
| onde fica a sala Amazonas? | (fora do escopo) | incidente_escalonamento | "sala" (de crise): aceitação indevida perto do domínio. |
| o sistema caiu e o chamado está parado em prioridade baixa | incidente_escalonamento | incidente_abertura | "sistema caiu" é vocabulário de abertura; rótulo discutível. |
| o card foi cancelado sozinho, dá pra reabrir? | cancelado + reabrir | Nenhuma | Os dois esperados no top-2: caso de "dois pedidos". |
| a luz da sala está piscando | (fora do escopo) | incidente_escalonamento | De novo "sala". |
| Meu chamado sobre a impressora… fila de identidades… | transferir_fila | Nenhuma | Longa, com vocabulário de vários tópicos; certo em 1º. |
| admin no servidor | acesso_privilegiado | Nenhuma | Curta; nota abaixo do mínimo absoluto; certo em 1º. |

## 5. Arquivo antigo (`config/fluxos.json`, 12 tópicos)

Teste `dados/avaliacao/legado_teste.jsonl`: 70 frases (60 do escopo, 10 fora). Sem conjunto
de validação próprio: limiares = percentil 10 da confiança fora-da-dobra no treino (não controla FAR).

| Método | F1-macro [IC 95%] | Acurácia | Top-3 | FAR [IC 95%] | FRR | Disparo errado | Multi (2 no top-3) | Multi (acertou 1) | p50 / p95 | Treino |
|---|---|---|---|---|---|---|---|---|---|---|
| atual | 0.468 [0.306–0.570] | 36.7% | 85.0% | 0.0% [0.0%–0.0%] | 56.7% | 1.4% (1) | 0.0% | 0.0% | 3.1 / 8.9 ms | 0.00 s |
| tfidf_logreg | 0.763 [0.621–0.848] | 71.7% | 93.3% | 30.0% [0.0%–62.5%] | 13.3% | 2.9% (2) | 0.0% | 0.0% | 1.5 / 2.0 ms | 0.57 s |
| tfidf_svm | 0.755 [0.610–0.830] | 65.0% | 95.0% | 30.0% [0.0%–62.5%] | 30.0% | 2.9% (2) | 0.0% | 0.0% | 1.3 / 2.0 ms | 0.02 s |
| bm25 | 0.564 [0.397–0.650] | 45.0% | 86.7% | 30.0% [0.0%–62.5%] | 50.0% | 2.9% (2) | 0.0% | 0.0% | 0.1 / 0.3 ms | 0.00 s |
| knn | 0.665 [0.512–0.760] | 61.7% | 95.0% | 20.0% [0.0%–50.0%] | 16.7% | 1.4% (1) | 0.0% | 0.0% | 2.3 / 3.5 ms | 0.03 s |
| hibrido H1 | 0.709 [0.569–0.801] | 65.0% | 95.0% | 30.0% [0.0%–62.5%] | 18.3% | 2.9% (2) | 0.0% | 0.0% | 1.6 / 2.3 ms | 0.04 s |
| hibrido H2 | não avaliado (Ollama indisponível) | | | | | | | | | |
| llm | não avaliado (Ollama indisponível) | | | | | | | | | |

O `atual` não aceita nada fora do escopo (FAR 0%), mas rejeita 57% das mensagens válidas.

## 6. Limitações

- Treino, validação e teste foram escritos pelo mesmo autor (a IA): os números tendem a ser otimistas.
- Só 40 frases fora do escopo na validação: o limiar de FAR é instável.
- O IC do F1 por bootstrap fica assimétrico (o F1-macro de reamostras tende a ser menor).
- `llm` e `hibrido H2` não foram avaliados (sem Ollama na máquina do teste).

## 7. Próximos passos

1. Rodar o bot com `bm25` e, após alguns dias, `python -m helpjira.ferramentas.exportar_duvidosas --dias 7`.
2. Rotular essas mensagens e montar uma validação maior (principalmente fora do escopo); reajustar.
3. Rodar o benchmark com o Ollama para medir `llm` e `hibrido H2`.

## 8. Como reproduzir

```bash
python -m helpjira.classificacao.avaliar --verificar-dados
python -m helpjira.classificacao.ajuste --fluxos config/fluxos_itsm.json --validacao dados/avaliacao/itsm_validacao.jsonl
python -m helpjira.classificacao.avaliar --fluxos config/fluxos_itsm.json --dados dados/avaliacao/itsm_teste.jsonl --saida docs/resultados/
python -m helpjira.classificacao.avaliar --fluxos config/fluxos.json --dados dados/avaliacao/legado_teste.jsonl --saida docs/resultados/ --sufixo _legado
```

## 9. Configuração em uso (`config/bot.json`)

```json
{"fluxos_arquivo": "config/fluxos_itsm.json", "classificador": "bm25",
 "llm": {"ativo": false, "host": "http://localhost:11434", "modelo": "gemma4:12b", "timeout": 15}}
```

Para voltar ao comportamento original: `"fluxos_arquivo": "config/fluxos.json"` e `"classificador": "atual"`.


---

# Rodada 2 — híbrido redesenhado (v2) e teste novo

## Por que o híbrido v1 perdeu para o bm25

Diagnóstico feito **só na validação** (o teste não foi usado para isso):

- Cada método acerta coisas diferentes: `bm25` é o melhor em paráfrase (95%) e em vizinhos
  confundíveis (88%); `tfidf_logreg` em erro de digitação (95%); `tfidf_svm` em mensagens com
  chave de card (100%). Pelo menos um dos três acerta **96,5%** das mensagens.
- O v1 só respondia quando `tfidf_logreg` e `bm25` **concordavam**. Das 49 mensagens que ele
  rejeitou, 26 foram por discordância — e nessas o `bm25` estava certo 16 vezes.

## Como o v2 funciona

Os três modelos (`bm25`, `tfidf_logreg`, `tfidf_svm`) pontuam a mensagem. Para cada assunto
candidato, um pequeno modelo combinador (regressão logística, 16 características) dá a nota final.
As características incluem: as notas de cada modelo, quantos modelos o põem em 1º, a fração de
palavras desconhecidas (sinal de erro de digitação) combinada com cada nota, o tamanho da mensagem
e sinais de "fora do escopo" (maior nota do bm25 e maior probabilidade dos outros dois).

- **Pesos do combinador:** aprendidos com validação cruzada no treino (as notas vêm sempre de
  modelos que não viram a frase; só os exemplos viram linhas de treino) mais **100 frases fora do
  escopo escritas só para treino** (`dados/treino/fora_escopo.jsonl`), com peso
  10 (escolhido na validação entre 1, 3, 6, 10 e 20).
- **Limiares** (validação): `tau_alto` = 0.5649 (responde), `tau_baixo` = 0.2016
  (abaixo disso, "Nenhuma das opções"); entre os dois fica a zona cinzenta (14.8%
  das mensagens na validação), que vai para o LLM quando ele estiver ligado.
- Não exige concordância entre os modelos.
- Na validação: F1 0.850, FAR 5.0%, FRR 18.5% — o melhor F1 entre
  todos os métodos na validação (SVM 0,840, bm25 0,831, híbrido v1 0,813).

## Teste novo (`dados/avaliacao/itsm_teste2.jsonl`, consultado uma única vez)

Como o teste antigo já tinha sido consultado (e eu já conhecia os erros dele), escrevi **antes de
rodar qualquer coisa** um teste novo: 210 frases (4 por tópico, 40 fora do escopo, 10 com dois
pedidos), nenhuma com similaridade ≥ 0,85 com treino, validação, teste antigo ou as frases fora do
escopo de treino. Relatório: `docs/resultados/benchmark_2026-12-13_teste2.md`.

| Método | F1-macro [IC 95%] | Acurácia | Top-3 | FAR | FRR | Disparo errado | p95 |
|---|---|---|---|---|---|---|---|
| atual | 0.680 [0.557–0.727] | 63.1% | 86.9% | 52.5% | 15.0% | 1.0% (2) | 133.9 ms |
| tfidf_logreg | 0.685 [0.574–0.724] | 58.8% | 95.0% | 5.0% | 36.9% | 0.5% (1) | 5.4 ms |
| tfidf_svm | 0.709 [0.598–0.750] | 62.5% | 94.4% | 12.5% | 31.2% | 1.0% (2) | 5.8 ms |
| bm25 | 0.787 [0.688–0.828] | 71.9% | 94.4% | 12.5% | 21.9% | 1.0% (2) | 0.5 ms |
| knn | 0.271 [0.180–0.310] | 19.4% | 97.5% | 2.5% | 78.8% | 0.0% (0) | 5.0 ms |
| hibrido | 0.714 [0.609–0.755] | 64.4% | 96.9% | 5.0% | 29.4% | 1.0% (2) | 10.8 ms |

### Acerto por tipo (teste novo)

| Método | parafrase | curta | erro_digitacao | com_card | vizinho_confundivel | fora_escopo | multi |
|---|---|---|---|---|---|---|---|
| bm25 | 75.0% | 85.7% | 66.7% | 77.8% | 53.6% | 87.5% | 60.0% |
| hibrido | 65.0% | 78.6% | 74.1% | 66.7% | 39.3% | 95.0% | 90.0% |
| tfidf_logreg | 60.0% | 75.0% | 70.4% | 58.3% | 32.1% | 95.0% | 100.0% |
| tfidf_svm | 65.0% | 75.0% | 77.8% | 66.7% | 28.6% | 87.5% | 90.0% |

### Leitura

1. **O v2 resolveu o problema do v1:** no teste antigo (só como referência, porque já tinha sido
   consultado) o híbrido subiu de 0,744 para **0.782**, quase
   igual ao `bm25` (0.791).
2. **No teste novo, o híbrido é o único com F1 alto que cumpre a meta de FAR ≤ 5%**
   (5.0% contra 12.5% do `bm25`).
   Em troca, rejeita mais mensagens válidas (FRR 29.4% contra
   21.9%).
3. **O `bm25` continua com o maior F1** (0.787), mas responde
   assunto errado para 12,5% das mensagens que não têm nada a ver.
4. **O critério do plano escolhe o `tfidf_logreg`:** ele empata estatisticamente com o híbrido e
   ganha no desempate por latência (5,4 ms contra 10,8 ms) — diferença sem efeito prático. O
   híbrido tem F1 maior e rejeita menos (29.4% contra
   36.9%).
5. **O que pesa a favor do híbrido no uso real:** quando ele rejeita, o assunto certo está entre as
   3 sugestões do "Você quis dizer…?" em 96.9% dos casos; quando o
   `bm25` aceita uma mensagem fora do escopo, responde algo errado. Com o LLM ligado, a zona
   cinzenta (cerca de 15% das mensagens) ainda pode ser desempatada.
6. **Onde o híbrido ainda perde para o bm25:** paráfrase e vizinhos confundíveis — o combinador
   aprendeu a confiar mais no logreg/SVM, porque na validação cruzada do treino o bm25 se sai
   pior do que em mensagens reais. Próximo passo natural: treinar o combinador com mensagens reais
   rotuladas (do `exportar_duvidosas`).
7. **Disparo errado:** 1,0% (2 de 210) para o híbrido e para o bm25 — no limite da meta.

### Cuidados com estes números

- O teste novo tem só 160 frases do escopo e 40 fora: os intervalos são largos.
- Todo o conjunto (treino, validação, testes, frases fora do escopo) foi escrito pelo mesmo autor.
- Com o Ollama indisponível aqui, `llm` e `hibrido + LLM` seguem sem avaliação.


---

# Rodada 3 — com o LLM (Ollama, gemma4:12b)

Rodado pelo usuário na máquina dele, com o Ollama local, no **mesmo teste novo**
(`itsm_teste2.jsonl`). As versões sem LLM repetiram exatamente os números da rodada 2 (o resultado
é reproduzível). Relatório: `docs/resultados/benchmark_2026-12-13_teste2_com_llm.md`.

| Método | F1-macro [IC 95%] | Acurácia | Top-3 | FAR | FRR | Disparo errado | % ao LLM | p50 / p95 |
|---|---|---|---|---|---|---|---|---|
| bm25 | 0,787 [0,688–0,828] | 71,9% | 94,4% | 12,5% | 21,9% | 1,0% | 0% | 0,3 ms / 0,4 ms |
| bm25 + LLM | 0,791 [0,692–0,832] | 73,1% | 94,4% | 12,5% | 19,4% | 1,0% | 10,5% | 0,5 ms / 17,9 s |
| hibrido | 0,714 [0,609–0,755] | 64,4% | 96,9% | 5,0% | 29,4% | 1,0% | 0% | 9 ms / 12 ms |
| **hibrido + LLM** | **0,846 [0,762–0,886]** | **81,9%** | 96,9% | **5,0%** | **8,8%** | 1,0% | 18,1% | 15 ms / 19,5 s |

Acerto por tipo do **hibrido + LLM**: paráfrase 90%, erro de digitação 89%, com card 81%, curta 86%,
vizinho confundível 61%, fora do escopo 95%, multi 100%.

**Uso do LLM:** 60 chamadas de desempate no total (22 do bm25, 38 do híbrido), **nenhuma falha**,
tempo médio de **18,9 s por chamada** (o carregamento inicial do modelo levou 27 s).

## Leitura

1. **O híbrido + LLM é o melhor em todas as métricas que importam:** maior F1 (0,846), único com
   FAR ≤ 5% e FRR baixa (8,8%), e acerta os dois pedidos em 100% das mensagens "multi". Pelo
   critério do plano, é o vencedor.
2. **Por que o LLM ajuda tanto o híbrido e pouco o bm25:** o híbrido rejeitava muitas mensagens
   válidas com o assunto certo entre os candidatos (top-3 de 96,9%). O LLM recebe só os 4
   candidatos e acerta a escolha. No bm25, a zona de dúvida é menor (10,5%) e ele já respondia
   (às vezes errado) mensagens que o LLM não chega a ver.
3. **O que o LLM não corrige:** respostas dadas com confiança e erradas (zona alta) não passam por
   ele. No híbrido foram 12 de 124 respostas no teste (9,7%), a maioria em vizinhos confundíveis
   com negação ("não quero reprocessar…"); 2 de mensagens fora do escopo.
4. **Custo:** 18% das mensagens esperam cerca de 19 s pela resposta (nesta máquina, sem GPU dedicada
   ou com o modelo em CPU). As outras 82% respondem em milissegundos. Mais chamadas que a meta de
   15% (definida na validação) foram para o LLM neste teste (18%).

## Configuração aplicada (`config/bot.json`)

`"classificador": "hibrido"`, `"llm": {"ativo": true, "modelo": "gemma4:12b", "timeout": 45}`.
O timeout passou de 15 s para 45 s porque cada chamada levou cerca de 19 s; com 15 s quase todas
estourariam e o bot cairia sempre para "Você quis dizer…?". Se o Ollama não estiver rodando, o bot
segue sem LLM (zona de dúvida vira "Você quis dizer…?") e o cliente se desliga por 5 minutos depois
de 3 falhas seguidas.

## Próximos passos sugeridos

- Tratar negação ("não quero / não é…") mandando essas mensagens para a zona de dúvida.
- Passar `virar_reporter` (modo `automatico`) para `perguntar`.
- Avisar no Slack quando a resposta vai demorar ("Analisando sua mensagem…") nos ~18% que vão ao LLM.
- Juntar mensagens reais (`exportar_duvidosas`) para um teste com dados de verdade.
