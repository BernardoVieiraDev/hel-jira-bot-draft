# AGENTS.md — orientações para agentes de código

Bot de Slack em Python que lê mensagens de um canal, descobre o assunto (fluxo), responde
na thread e, se o fluxo tiver uma automação, chama uma regra do **Jira Automation** por
webhook, passando parâmetros tirados da mensagem. Código e comentários em **português**.

## Mapa rápido

| Quero mexer em… | Arquivo |
|---|---|
| Comandos de terminal (`--testar`, `--disparar`, `--autoteste`) | `main.py` |
| `.env`, `config/bot.json`, caminhos, constantes, log, IDs de admin | `helpjira/config.py` |
| Escolha do arquivo de fluxos, do classificador e do LLM (não é segredo) | `config/bot.json` |
| Normalização de texto (acentos, formatação do Slack) | `helpjira/texto.py` |
| Leitura, validação e recarga do arquivo de fluxos (`FLUXOS_ARQUIVO`) | `helpjira/fluxos.py` |
| Como uma mensagem vira um fluxo (estratégias, padrão Strategy) | `helpjira/classificacao/` |
| Contrato `Resultado`/`Classificador` e base das estratégias | `helpjira/classificacao/base.py` |
| Algoritmo original (linha de base, **não muda**) | `helpjira/classificacao/atual.py` |
| Escolha da estratégia, parâmetros, retreino atômico | `helpjira/classificacao/registro.py` |
| Pré-processamento dos métodos de ML (cards, números, stopwords, TF-IDF) | `helpjira/classificacao/preprocessamento.py` |
| Métodos: `tfidf_logreg.py`, `tfidf_svm.py`, `bm25.py`, `knn.py`, `hibrido.py`, `llm.py` | `helpjira/classificacao/` |
| Ajuste (CV no treino + limiares na validação) → `config/classificacao.json` | `helpjira/classificacao/ajuste.py` |
| Benchmark e verificação dos dados de avaliação; métricas | `helpjira/classificacao/avaliar.py`, `metricas.py` |
| Compatibilidade (`classificar()` e `CASOS_AUTOTESTE` antigos) | `helpjira/classificador.py` |
| Cliente do LLM (schema, timeout, cache, circuit breaker) e prompts | `helpjira/llm/cliente.py`, `prompts.py` |
| Usos de LLM no bot: U1 `desempate.py`, U2 `extracao.py`, U3 `dois_pedidos.py`, U4 `resumo.py` | `helpjira/llm/` |
| Ferramentas offline (sugerir exemplos, exportar dúvidas do log, rascunho de tópico) | `helpjira/ferramentas/` |
| Modo da automação, parâmetros (extrair/validar), validação do bloco `automacao` | `helpjira/parametros.py` |
| Chamada do webhook e busca da conta do Jira pelo e-mail | `helpjira/jira.py` |
| Pedidos esperando confirmação ou aprovação (memória) | `helpjira/pedidos.py` |
| Textos, botões e formulário do Slack (Block Kit) | `helpjira/slack/mensagens.py` |
| Eventos do Slack: mensagem, cliques, formulário | `helpjira/slack/app.py` |
| Fluxos e automações (dados, não código) | `config/fluxos.json` (antigo, 12 tópicos) e `config/fluxos_itsm.json` (40 tópicos) |
| Parâmetros/limiares ajustados, por arquivo de fluxos (gerado pelo ajuste) | `config/classificacao.json` |
| Conjuntos de avaliação (validação e teste, JSON Lines) | `dados/avaliacao/` |
| Relatórios do benchmark | `docs/resultados/` |

Dependências entre módulos, sem ciclos (não crie um):
`config` ← `texto` ← `parametros` ← `fluxos` ← `classificacao/*` ← `classificador`;
`llm/*` usa `config`, `parametros` e `texto` (nunca `slack` nem `jira`); `classificacao/hibrido.py`
e `classificacao/llm.py` usam `llm/*`; `jira` usa `config` e `parametros`; `slack/*` usa todos;
`main.py` usa todos. Só `slack/app.py` fala com a API do Slack; só `jira.py` faz HTTP para o Jira;
só `llm/cliente.py` fala com o Ollama.

## Comandos

```bash
pip install -r requirements-dev.txt        # slack_bolt, scikit-learn, ollama + pytest
python -m pytest -q                        # todos os testes (sem rede, sem Ollama; ~1 min)
python -m pytest -m benchmark              # benchmark de teste no conjunto legado (lento)
python -m pytest -m ollama -s              # U1/U2 com o Ollama de verdade (pulado se ele não responder)
python main.py --autoteste                 # casos documentados do classificador "atual"
python main.py --testar "texto"            # fluxo, modo e parâmetros; NÃO dispara nada
python main.py --testar "texto" --classificador hibrido --fluxos config/fluxos_itsm.json
python main.py --disparar "texto"          # DISPARA a automação de verdade no Jira (cuidado)
python main.py                             # sobe o bot (precisa do .env)

# Classificação: dados, ajuste e benchmark
python -m helpjira.classificacao.avaliar --verificar-dados
python -m helpjira.classificacao.ajuste --fluxos config/fluxos_itsm.json \
    --validacao dados/avaliacao/itsm_validacao.jsonl [--metodos tfidf_logreg,bm25,hibrido]
python -m helpjira.classificacao.avaliar --fluxos config/fluxos_itsm.json \
    --dados dados/avaliacao/itsm_teste.jsonl --metodos atual,tfidf_logreg,tfidf_svm,bm25,knn,hibrido,llm \
    --saida docs/resultados/
python -m helpjira.classificacao.avaliar --fluxos config/fluxos.json \
    --dados dados/avaliacao/legado_teste.jsonl --sufixo _legado

# Ferramentas offline (gravam só em dados/revisao/, para revisão humana)
python -m helpjira.ferramentas.sugerir_exemplos --fluxo <id> --n 20
python -m helpjira.ferramentas.exportar_duvidosas --dias 7 [--pre-rotular-com-llm]
python -m helpjira.ferramentas.rascunho_fluxo "descrição do novo tópico"
```

Rode `python -m pytest -q` antes e depois de qualquer mudança.

## Regras importantes

1. **O `atual` não muda; melhorias vão em estratégias novas.** `classificacao/atual.py` é de
   propósito o algoritmo simples (palavra-chave por trecho, vence a mais longa; senão Jaccard +
   difflib com limiar 0.35): é a linha de base. Os erros conhecidos (ex.: o caso IAC +
   "cancelado automaticamente") estão em `CASOS_AUTOTESTE` e devem continuar acontecendo.
   `tests/classificacao/test_atual.py` compara a saída com `snapshot_atual.json` (gerado antes da
   reorganização); não regenere o snapshot sem aprovação. Com `CLASSIFICADOR=atual` e
   `config/fluxos.json` (sem `config/bot.json`), o bot se comporta exatamente como antes.
2. **Automação nova é configuração, não código.** Adicionar ou alterar fluxos, automações,
   parâmetros ou modos se faz em `config/fluxos.json` (+ segredo no `.env`). O bot recarrega
   os dois sozinho, sem reiniciar. Só mude código se a funcionalidade não existir.
3. **Dependências:** `slack_bolt`, `scikit-learn` (estratégias de ML) e `ollama` (LLM), mais a
   biblioteca padrão (`urllib`, não `requests`). `sklearn` e `ollama` são importados **só dentro**
   dos módulos que os usam: o `atual` funciona sem eles. BM25 é implementado no projeto (sem
   `rank_bm25`). `pytest` só para desenvolvimento.
4. **Segredos:** nunca leia, imprima, registre em log nem faça commit do `.env`. Para conferir,
   veja só se as chaves existem. Detalhes técnicos de erro vão para o log, nunca para o canal.
5. **Não dispare automações reais para testar.** Use `--testar` ou os testes simulados
   (`tests/test_slack_simulado.py`). `--disparar` mexe em cards de verdade.
6. **Avaliação honesta.** O conjunto de teste (`dados/avaliacao/*_teste.jsonl`) só é usado no
   benchmark, uma vez por método. Hiperparâmetros: validação cruzada no treino; limiares: conjunto
   de validação (`ajuste.py` recusa um arquivo de teste). Frases geradas por LLM nunca entram em
   teste/validação.
7. **Reprodutibilidade:** `random_state=42` em tudo que é aleatório; LLM com `temperature: 0`.

## Classificação (helpjira/classificacao/)

Contrato (`base.py`): `Resultado(flow_id, confianca, metodo, etapa, detalhe, candidatos, usou_llm,
ms, zona, segundo)`; `como_dict()` devolve o dict antigo (`flow_id`, `etapa`, `detalhe`, `nota`).
Estratégias novas herdam `ClassificadorBase` e implementam `_treinar(fluxos)`,
`pontuar(texto)` (sem limiar) e `decidir(pontos, **limiares)`; `classificar()` = os dois +
tempo. `obter_classificador()` (registro) treina com `obter_fluxos()`, lê os parâmetros de
`config/classificacao.json` (chave = nome do arquivo de fluxos) e retreina sozinho quando o
arquivo de fluxos ou o `classificacao.json` muda; o treino roda inteiro antes da troca (atômica)
e, se falhar, mantém o modelo anterior e loga ERROR.

**Como adicionar uma estratégia:** 1) crie `classificacao/<nome>.py` com a classe (herde
`ClassificadorBase`, defina `nome` e `PADROES`); 2) registre em `CLASSIFICADORES`
(`registro.py`, como `"modulo:Classe"`); 3) inclua em `ESTRATEGIAS` de
`tests/classificacao/test_contrato.py`; 4) se tiver hiperparâmetros/limiares, inclua a grade em
`ajuste.py`; 5) rode o ajuste e o benchmark e registre o relatório em `docs/resultados/`.

Híbrido (v2, empilhamento): `bm25` + `tfidf_logreg` + `tfidf_svm` (calibrado); um combinador
logístico (`CARACTERISTICAS` em `hibrido.py`, pesos em `config/classificacao.json`) dá a nota de
cada candidato. Pesos aprendidos no ajuste com validação cruzada no treino + frases fora do escopo
de `dados/treino/fora_escopo.jsonl` (só treino). Zona **alta** (nota ≥ `tau_alto`) responde;
**baixa** (< `tau_baixo`) e **cinzenta** sem LLM viram "Nenhuma das opções" + "Você quis dizer…?"
(top-3); cinzenta com LLM -> desempate entre os top-4. Com `CLASSIFICADOR=atual` não há
"Você quis dizer…?". Testes: `itsm_teste.jsonl` (rodada 1, já consultado) e `itsm_teste2.jsonl`
(rodada 2); resultados em `docs/RESULTADOS_CLASSIFICACAO.md`.

## Princípios de LLM (valem para todo uso)

1. **Nunca decide sozinho uma ação.** O LLM sugere; validação determinística (ids, JSON Schema,
   `validar_parametros`) e a confirmação de quem pediu/do admin continuam obrigatórias. Se o
   **assunto** (U1, desempate) ou um **parâmetro** (U2) veio do LLM, o pedido **não** dispara
   direto nem vai direto ao admin: vira "perguntar" (botões para quem pediu, com o aviso
   "confira") — `processar_fluxo(..., assunto_do_llm=True)` e `sugeridos`.
2. **Só quando o barato falhou:** regex, classificador ou top-1 claro vêm antes.
3. **Desligável e tolerante a falhas:** `"llm": {"ativo": false}` no `config/bot.json` (padrão)
   desliga tudo. Timeout, erro de
   conexão ou JSON inválido -> segue sem LLM, com WARNING. 3 falhas seguidas -> desliga 5 min.
4. **Saída estruturada sempre** (`format=<JSON Schema>`), `temperature: 0`, cache de 500 entradas.
5. **Dados:** Ollama local; mande só a mensagem e os candidatos; `limpar_para_llm()` mascara
   e-mails, tokens, links e menções; o log tem só "uso / tempo / ok", **nunca** o prompt.
6. **Medir:** `ClienteLLM.estatisticas` (chamadas, ok, falhas, cache, ms) por uso; a cada 10 min
   de uso o log ganha `llm resumo uso=... chamadas=... fallback=...% ms_medio=...`.

Usos no bot: U1 desempate (zona cinzenta do híbrido), U2 extração de obrigatórios faltantes
(pré-preenche), U3 dois pedidos (pergunta qual tratar primeiro), U4 resumo para o admin (modo
admin, mensagem > 300 caracteres). **Não usar LLM** para: o texto de resposta do fluxo, "Você quis
dizer…?", a decisão de disparar, validação de card/data/número, permissões.

## Arquivo de fluxos (formato)

Qual arquivo: `"fluxos_arquivo"` no `config/bot.json` (padrão `config/fluxos.json`) ou `--fluxos`
no `main.py`; trocar de arquivo pede reinício, mudanças dentro dele valem sozinhas.
Prioridade das opções: `--fluxos`/`--classificador` > variável de ambiente (`FLUXOS_ARQUIVO`,
`CLASSIFICADOR`, `LLM_*`, `OLLAMA_*`) > `config/bot.json` > padrão. Os testes ignoram o
`bot.json` (`tests/conftest.py` volta para `fluxos.json` + `atual` + LLM desligado), e o
`--autoteste` sempre testa o `atual` no `config/fluxos.json`.
Resultado dos testes e decisão atual (`hibrido` + LLM + `fluxos_itsm.json`): `docs/RESULTADOS_CLASSIFICACAO.md`.
Lista de fluxos. Campos obrigatórios: `id`, `titulo`, `palavras`, `exemplos`, `resposta`.
Opcionais: `categoria`, `descricao` (texto; usada pelo LLM e pelos métodos de ML) e `automacao`:

```jsonc
"automacao": {
  "webhook_url": "https://api-private.atlassian.com/automation/webhooks/...",
  "token_env": "TOKEN_NOME",            // nome da variável do .env com o segredo
  "modo": "perguntar",                  // automatico | perguntar | admin
  "pergunta": "Quer que eu ... {card}?",// opcional; aceita {titulo}, {cards}, {<parametro>}
  "parametros": [
    {"nome": "card", "rotulo": "Chave do card", "tipo": "card", "projetos": ["SD"]},
    {"nome": "motivo", "tipo": "texto_longo", "obrigatorio": false, "regex": "motivo:\\s*(.+)"}
  ]
}
```

- `webhook_url` vazio = automação desligada (o fluxo só responde).
- Tipos: `card`, `texto`, `texto_longo`, `numero`, `opcoes` (com `"opcoes": [...]`), `data`.
  `obrigatorio` padrão `true`. `regex`: o 1º grupo vira o valor. `padrao`, `ajuda` opcionais.
- Sem `parametros`: pede só um card (ou nada, com `"precisa_card": false`). Sem `modo`:
  `"confirmar": false` = automatico; senão perguntar. Mantenha essa compatibilidade.
- Nomes reservados (não usar em parâmetros): ver `NOMES_RESERVADOS` em `parametros.py`.
- O carregamento valida tudo e dá erro claro; com erro, o bot mantém a versão anterior.

## O que o webhook recebe (usar na regra do Jira como `{{webhookData.X}}`)

Cada parâmetro pelo nome, mais: `card` (primeiro card), `cards`, `issues` (para a regra agir
nos cards; o gatilho precisa estar em "issues fornecidas no webhook"), `mensagem`, `usuario`
(ID do Slack), `canal`, `fluxo`, `parametros`, `usuario_email`, `usuario_nome`,
`usuario_jira` (accountId; use em Reporter/Assignee), `aprovado_por` (modo admin).
O segredo vai no cabeçalho `X-Automation-Webhook-Token`.

## Modos e fluxo de uma mensagem

`slack/app.py::tratar_mensagem`: ignora outros canais, bots, subtipos e respostas em thread →
`obter_classificador().classificar()` → (U3: dois pedidos confirmados -> botões "qual trato
primeiro?") → "Nenhuma das opções": estratégias novas mostram "Você quis dizer…?" (top-3 +
"Nenhum desses"; só quem escreveu clica; a escolha segue o caminho normal abaixo), o `atual`
responde o texto padrão → `processar_fluxo()`: sem automação: só responde → extrai/valida
parâmetros (U2) →
- faltou dado (qualquer modo): botão **Preencher dados** → formulário (modal) validado;
- `automatico`: dispara na hora;
- `perguntar`: botões para quem pediu (só ele pode clicar);
- `admin`: mensagem no canal `SLACK_ADMIN_CHANNEL_ID`; só `SLACK_ADMIN_IDS` (ou, se vazio,
  qualquer membro do canal) aprova/recusa; quem pediu é avisado na thread.

Pedidos pendentes ficam em memória (`pedidos.py`, validade 24 h); `retirar_pendente()` é o
que impede disparo duplo. Reiniciar o bot perde os pendentes.

## Limitações conhecidas (não são bugs a "corrigir" sem combinar)

- O Jira responde 200 ao **receber** o webhook, antes de a regra rodar: o bot diz "Pedido
  enviado", não "feito". Falhas da regra só aparecem no audit log da regra no Jira.
  (Há um plano para confirmar via entity property no card; ainda não implementado.)
- O Reporter/Assignee só aceita accountId: precisa dos escopos `users:read` e
  `users:read.email` no app do Slack e de `JIRA_URL`/`JIRA_EMAIL`/`JIRA_API_TOKEN` no `.env`.

## Onde investigar problemas

- `logs/bot.log`: cada mensagem (`canal=... fluxo=... parametros=... erros=... metodo=...
  confianca=... candidatos=[top-3] usou_llm=... ms=... zona=...`), cada disparo
  (`automacao fluxo=... email=... jira=... ok=...`), usos do LLM (`llm uso=... ok em N ms` ou
  `falhou (Tipo)`) e mensagens ignoradas com o motivo. `exportar_duvidosas` lê esse formato.
- Subida: `fluxos=<arquivo> (N fluxos) classificador=<nome>` e o tempo de treino.
- Nenhuma linha de mensagem no log = o evento não chegou (bot fora do canal, outro canal,
  dois bots rodando ao mesmo tempo, evento não assinado no manifesto).
- `missing_scope` no log = falta escopo no app do Slack (reinstalar o app depois de mudar).
- Audit log da regra no Jira: "requires work item(s)" = card inexistente ou fora do projeto
  da regra; "Reporter is required" = `usuario_jira` chegou vazio.
