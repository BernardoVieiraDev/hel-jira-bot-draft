# Plano de execução — Reorganização do código e LLM modular no HelpJira

> **Para a IA que vai executar este plano.** Leia este documento inteiro, o `AGENTS.md` da raiz e o
> `docs/RESULTADOS_CLASSIFICACAO.md` antes de começar. **Faça tudo de uma vez, direto na pasta do
> projeto**, sem parar para pedir aprovação e **sem fazer commits** (não use git para nada). As
> seções abaixo são só uma ordem sugerida de trabalho, não etapas com parada. No fim, rode
> `python -m pytest -q` e `python main.py --autoteste` e entregue com tudo verde.
> Código, comentários, mensagens e documentos em **português**.

---

## 0. Contexto

O HelpJira é um bot de Slack (Python, `slack_bolt`, Socket Mode). Ele lê mensagens de um canal,
classifica o assunto em um **fluxo** (`config/fluxos_itsm.json`, 40 tópicos), responde na thread e,
se o fluxo tiver automação, chama uma regra do Jira Automation por webhook.

O trabalho anterior (ver `docs/PLANO_CLASSIFICACAO_E_LLM.md`) criou vários classificadores e o uso de
um LLM local. Tudo funciona e está testado: 438 testes passam, e o melhor resultado medido é o
**híbrido + LLM** (F1 0,846 no teste novo). O problema agora é a **organização**:

- `helpjira/classificacao/` mistura algoritmos, base, avaliação e orquestração na mesma pasta;
- `helpjira/llm/` não tem um ponto único de entrada: o Slack e os classificadores chamam o cliente
  e cada uso separadamente;
- o cliente do LLM é **específico do Ollama**: o pacote `ollama` é importado direto,
  `think=False` está fixo para o gemma4 e a configuração só tem `host`/`modelo`. Trocar de modelo
  ou de servidor hoje exige mexer em código.

**Objetivos deste plano:**

1. Reorganizar `helpjira/classificacao/` em pastas: **base**, **algoritmos**, **avaliação** e um
   **orquestrador**.
2. Deixar só os algoritmos que importam: as três peças do híbrido (`bm25`, `tfidf_logreg`,
   `tfidf_svm`), o `hibrido`, o `llm` e o `atual` (linha de base). **Remover o `knn`.**
3. Reorganizar `helpjira/llm/` em pastas, com um **orquestrador** como porta única.
4. Tornar o LLM **modular**: trocar de modelo ou de servidor só pela configuração. Para isso,
   criar uma camada de **provedores** (Ollama primeiro, e qualquer servidor compatível com a API
   da OpenAI), sem nada específico de um modelo no código.
5. Tirar a lógica da mensagem de dentro do `slack/app.py`.
6. Centralizar os comandos de manutenção no `main.py`.

**Fora do escopo:** mudar regras de classificação, limiares, pesos, prompts, textos do Slack ou
automações; adicionar algoritmos novos; usar serviços de LLM externos (nuvem) por padrão.

---

## 1. Regras para a execução

1. **Refatoração pura.** Nenhuma mudança de comportamento. Para a mesma configuração, cada mensagem
   tem de dar o mesmo resultado (fluxo, etapa, nota, candidatos, zona). Isso vale também para:
   - os números do benchmark sem LLM no `itsm_teste2.jsonl`:
     - `bm25` F1 0,787;
     - `hibrido` F1 0,714;
     - `tfidf_logreg` F1 0,685;
     - `tfidf_svm` F1 0,709;
   - a saída do `--testar`;
   - os textos e botões do Slack.
2. **O `atual` não muda.** `tests/classificacao/test_atual.py` compara com
   `snapshot_atual.json`; não regenere o snapshot. `--autoteste` continua 6/6.
3. **Testes:**
   - todos os testes atuais passam. Mover um teste de lugar e corrigir o import é permitido;
     mudar uma expectativa não é;
   - o número final pode ser menor só pelos testes do `knn` removidos. Liste quais foram.
4. **Segredos:** não leia, não imprima e não altere o `.env`. Para conferir variáveis, veja só se a
   chave existe.
5. **Não dispare automações reais** (`--disparar` está proibido). Use `--testar` e os testes simulados.
6. **Dependências:**
   - Não adicione pacotes novos.
   - O provedor compatível com OpenAI usa `urllib` da biblioteca padrão (o projeto já faz assim
     no `jira.py`).
   - `ollama` e `sklearn` continuam importados **só dentro** dos módulos que os usam.
7. **Sem atalhos de compatibilidade espalhados.**
   - Quando um módulo mudar de lugar, atualize todos os imports.
   - Única exceção: `helpjira/classificador.py` continua existindo (ver `AGENTS.md`).
8. **Mantenha o `AGENTS.md` e o `README.md` atualizados** ao final.

---

## 2. Estado atual (o que existe hoje)

```
helpjira/
  config.py            .env + config/bot.json; config_llm() lê o bloco "llm" (ativo, host, modelo, timeout)
  texto.py fluxos.py parametros.py jira.py pedidos.py      núcleo (não mexer)
  classificador.py     atalho de compatibilidade (classificar(), CASOS_AUTOTESTE)
  classificacao/
    __init__.py        expõe obter_classificador, Resultado, criar, CLASSIFICADORES
    base.py            Resultado (dataclass), Classificador (Protocol), ClassificadorBase
    preprocessamento.py  preprocessar, tokens, amostras_de_treino, criar_vetorizador, regressao_logistica
    _tfidf.py          BaseTfidf (comum a logreg/svm/knn)
    registro.py        CLASSIFICADORES ("nome": "modulo:Classe"), criar, obter_classificador (treino, retreino atômico), ler_parametros, parametros_para
    atual.py           algoritmo original (linha de base)
    bm25.py            IndiceBM25 + BM25 (com zona cinzenta opcional para o LLM)
    tfidf_logreg.py tfidf_svm.py knn.py
    hibrido.py         v2: empilhamento bm25 + logreg + svm, CARACTERISTICAS, combinador
    llm.py             ClassificadorLLM (só LLM, para comparação)
    metricas.py        métricas do benchmark
    ajuste.py          CV no treino + limiares na validação -> config/classificacao.json (CLI)
    avaliar.py         verificação dos dados + benchmark + relatório (CLI)
  llm/
    __init__.py
    cliente.py         ClienteLLM (ollama.Client direto, think=False, cache LRU 500, circuit breaker,
                       estatísticas, verificar_conexao, aquecer, falhas_para_desligar),
                       ClienteLLMFalso, validar_schema, ErroLLM, obter_cliente, definir_cliente
    prompts.py         todos os prompts e schemas + limpar_para_llm
    desempate.py       U1 desempatar(cliente, texto, candidatos)
    extracao.py        U2 extrair_faltantes(cliente, texto, auto, brutos)
    dois_pedidos.py    U3 confirmar_dois_pedidos(cliente, texto, fa, fb)
    resumo.py          U4 resumir(cliente, texto)
  slack/
    app.py             iniciar_slack() com TODAS as funções dentro (processar_fluxo, oferecer_opcoes,
                       tratar_mensagem, cliques, formulário) — chama obter_cliente/extrair_faltantes/
                       confirmar_dois_pedidos/resumir diretamente
    mensagens.py       Block Kit
  ferramentas/         _comum.py (cliente_offline usa ClienteLLM), sugerir_exemplos, exportar_duvidosas, rascunho_fluxo
main.py                --testar, --disparar, --autoteste, --fluxos, --classificador
config/  bot.json (classificador "hibrido", llm ativo, gemma4:12b, timeout 45), classificacao.json, fluxos*.json
dados/   avaliacao/*.jsonl, treino/fora_escopo.jsonl
tests/   classificacao/, llm/, test_*.py, conftest.py (volta para atual + fluxos.json + LLM desligado)
bot_antigo.py, config/fluxos.backup.json   arquivos antigos na raiz
```

**Quem chama o LLM hoje** (tudo isso deve passar pelo orquestrador novo):
- `classificacao/hibrido.py` e `bm25.py`: `obter_cliente()` + `desempatar()`;
- `classificacao/llm.py`: `obter_cliente()` + prompts;
- `slack/app.py`: `obter_cliente()`, `extrair_faltantes`, `confirmar_dois_pedidos`, `resumir`;
- `classificacao/avaliar.py` (benchmark): `ClienteLLM(timeout=...)`, `verificar_conexao`, `aquecer`, `falhas_para_desligar`;
- `ferramentas/_comum.py`: `ClienteLLM()` mesmo com o LLM desligado no bot.

---

## 3. Decisões já tomadas

| Assunto | Decisão |
|---|---|
| `atual` | **Fica**, como linha de base e plano B (o snapshot depende dele). |
| `knn` | **Sai**: código, registro, grade do ajuste, testes, `config/classificacao.json` (as duas chaves) e `METODOS_PADRAO`. Os relatórios antigos em `docs/resultados/` ficam como histórico. |
| `bot_antigo.py` e `config/fluxos.backup.json` | Mover para `arquivo/` na raiz, com um `arquivo/LEIAME.md` de uma linha explicando. Não apagar. |
| Comandos de manutenção | Centralizar no `main.py` (ver Parte 5). Os módulos continuam executáveis com `python -m`. |

---

## 4. Estrutura final

```
helpjira/
  config.py texto.py fluxos.py parametros.py jira.py pedidos.py classificador.py
  classificacao/
    __init__.py              API pública: obter_classificador, criar, Resultado, ALGORITMOS
    orquestrador.py          (era registro.py) escolhe, treina, retreina, troca atômica
    base/
      __init__.py
      contrato.py            (era base.py) Resultado, Classificador, ClassificadorBase
      preprocessamento.py
      tfidf_comum.py         (era _tfidf.py) BaseTfidf
    algoritmos/
      __init__.py
      atual.py bm25.py tfidf_logreg.py tfidf_svm.py hibrido.py llm.py
    avaliacao/
      __init__.py
      metricas.py
      ajuste.py              CLI: python -m helpjira.classificacao.avaliacao.ajuste
      benchmark.py           (parte de benchmark do avaliar.py) CLI
      verificar_dados.py     (parte de verificação do avaliar.py) CLI + ler_jsonl
  llm/
    __init__.py              API pública = o orquestrador
    orquestrador.py          porta única (ver 6.2)
    configuracao.py          ConfiguracaoLLM (dataclass) lida de config.config_llm()
    nucleo/
      __init__.py
      cliente.py             ClienteLLM agnóstico de provedor: cache, circuit breaker, estatísticas, validação
      esquema.py             validar_schema, ErroLLM
      seguranca.py           limpar_para_llm
      falso.py               ClienteLLMFalso / ProvedorFalso para testes
    provedores/
      __init__.py            PROVEDORES (registro nome -> "modulo:Classe"), criar_provedor
      base.py                Protocol Provedor + RespostaProvedor + Capacidades
      ollama.py              ProvedorOllama (o código Ollama que hoje está no cliente)
      openai_compativel.py   ProvedorOpenAICompativel (urllib; LM Studio, llama.cpp server, vLLM, LocalAI...)
    prompts/
      __init__.py
      classificacao.py       classificar + desempate
      parametros.py          extração
      admin.py               dois pedidos + resumo
      ferramentas.py         sugerir exemplos + rascunho de fluxo
    usos/
      __init__.py
      desempate.py extracao.py dois_pedidos.py resumo.py   (recebem o cliente; sem obter_cliente)
  slack/
    app.py                   só iniciar_slack(): cria o App, registra handlers, sobe o Socket Mode
    fluxo_mensagem.py        tratar_mensagem, processar_fluxo, oferecer_opcoes, cliques de sugestão
    acoes.py                 executar, finalizar, enviar_para_admin, pedido_do_clique, botões, formulário
    mensagens.py
  ferramentas/  (como está; usa o orquestrador do LLM)
arquivo/  bot_antigo.py  fluxos.backup.json  LEIAME.md
tests/
  classificacao/{base,algoritmos,avaliacao}/ + test_orquestrador.py + test_atual.py (+ snapshot)
  llm/{nucleo,provedores,usos}/ + test_orquestrador.py + test_ollama_real.py
  slack/test_slack_simulado.py
  test_config_fluxos.py test_parametros.py test_classificador.py test_ferramentas.py conftest.py
```

Dependências entre pacotes, sem ciclos:

```
config <- texto <- parametros <- fluxos <- classificacao/base <- classificacao/algoritmos <- classificacao/orquestrador
llm/nucleo <- llm/provedores ; llm/prompts ; llm/usos <- llm/orquestrador
classificacao/algoritmos (hibrido, bm25, llm) -> llm/orquestrador   (nunca llm/nucleo ou provedores direto)
slack/* -> classificacao, llm/orquestrador, jira, pedidos ; main.py -> todos
```

---

## Parte 1 — Reorganizar `classificacao/` e remover o `knn`

**Tarefas**
1. Mova os arquivos que só mudam de lugar:
   - `base.py` → `base/contrato.py`;
   - `_tfidf.py` → `base/tfidf_comum.py`;
   - `preprocessamento.py` → `base/`;
   - os algoritmos → `algoritmos/`;
   - `metricas.py` e `ajuste.py` → `avaliacao/`;
   - `registro.py` → `orquestrador.py`.
2. Divida `avaliar.py` em `avaliacao/verificar_dados.py` (`ler_jsonl`, `verificar_conjunto`,
   `verificar_dados`, `PADROES`) e `avaliacao/benchmark.py` (`_modelos`, `escolher`,
   `relatorio_md`, `benchmark`). Cada um com o próprio `main()`.
3. No orquestrador:
   - renomeie `CLASSIFICADORES` → `ALGORITMOS`, com os caminhos novos;
   - mantenha `criar`, `obter_classificador`, `ler_parametros`, `parametros_para`, `nomes_validos`,
     `validar_nome` e `limpar_cache`.
4. Remova o `knn` dos seguintes lugares:
   - `algoritmos/knn.py`;
   - `ALGORITMOS`;
   - `GRADES` no ajuste;
   - `ESTRATEGIAS` no `test_contrato.py`;
   - `METODOS_PADRAO`;
   - as chaves `"knn"` de `config/classificacao.json`, nas duas entradas;
   - qualquer menção no código.
5. Atualize todos os imports, inclusive em `slack/`, `main.py`, `ferramentas/` e `tests/`.
   - Os testes que usam `monkeypatch` em atributos de módulo (ex.: `registro.criar`) passam a
     apontar para o módulo novo.
6. Mova os testes para a mesma estrutura (`tests/classificacao/base/`, `algoritmos/`,
   `avaliacao/`). O `gerar_snapshot.py` e o `snapshot_atual.json` ficam onde o
   `test_atual.py` ficar.

**Confira**
- Todos os testes passam, exceto os removidos do `knn`; liste-os.
- `--autoteste` dá 6/6.
- O benchmark sem LLM no `itsm_teste2.jsonl` (`bm25,tfidf_logreg,tfidf_svm,hibrido`) dá exatamente
  os F1 da Regra 1. Rode com `--saida` numa pasta temporária, sem gravar em `docs/`.
- `grep -rn "knn" helpjira tests config` não encontra nada; mostre a saída.


---

## Parte 2 — Reorganizar `llm/` (sem mudar comportamento ainda)

**Tarefas**
1. Separe `llm/cliente.py` em `nucleo/cliente.py` (`ClienteLLM`), `nucleo/esquema.py`
   (`validar_schema`, `ErroLLM`) e `nucleo/falso.py` (`ClienteLLMFalso`). Mova `limpar_para_llm`
   para `nucleo/seguranca.py`.
2. Separe `prompts.py` em `prompts/classificacao.py`, `parametros.py`, `admin.py` e
   `ferramentas.py`, sem mudar uma vírgula dos textos. Os prompts usam `limpar_para_llm` de
   `nucleo/seguranca.py`.
3. Mova os usos para `usos/`, mantendo as assinaturas, que recebem o cliente.
4. Atualize imports e testes (`tests/llm/nucleo/`, `tests/llm/usos/`).

**Confira:** todos os testes passam; nenhum texto de prompt mudou (compare os textos antes e depois).


---

## Parte 3 — Provedores: LLM modular (trocar de modelo/servidor só pela configuração)

### 3.1 Contrato do provedor (`llm/provedores/base.py`)

```python
@dataclass
class Capacidades:
    schema_json: bool        # o servidor aceita JSON Schema na requisição (saída estruturada)
    modo_json: bool          # aceita ao menos "responda só JSON" (json mode)

@dataclass
class RespostaProvedor:
    texto: str               # conteúdo bruto devolvido pelo modelo
    ms: float

class Provedor(Protocol):
    nome: str                # "ollama", "openai_compativel", "falso"
    modelo: str
    capacidades: Capacidades
    def gerar(self, sistema: str, usuario: str, schema: dict, timeout: float) -> RespostaProvedor: ...
    def verificar(self) -> bool: ...      # servidor responde? (timeout curto próprio, sem afetar as chamadas)
    def aquecer(self, timeout: float) -> float | None: ...   # carrega o modelo; ms ou None
```

Regras para todo provedor:
- `temperature` 0 sempre.
- Erros de rede ou HTTP e timeout **levantam exceção**. O cliente é que trata, conta a falha e
  segue sem LLM.
- O provedor nunca grava o prompt no log.
- Opções específicas de um modelo ou servidor vêm de `opcoes` na configuração (dict repassado
  ao provedor). **Nada de nome de modelo no código.**

### 3.2 `ProvedorOllama` (`provedores/ollama.py`)
- O código que hoje está em `ClienteLLM._chamar`/`verificar_conexao`/`aquecer` vem para cá.
- O `think=False` deixa de ser fixo. Vira a opção `opcoes.pensar`, com padrão `false`. A lógica
  de "se o cliente ou o modelo não aceitar o parâmetro, tenta sem" continua.
- `schema_json=True`: usa `format=<schema>`.
- Outras opções do Ollama (ex.: `num_ctx`, `keep_alive`) passam por `opcoes`, sem código novo.

### 3.3 `ProvedorOpenAICompativel` (`provedores/openai_compativel.py`)
- `POST {url}/chat/completions` via `urllib`, com `model`, `messages`, `temperature: 0`.
- Saída estruturada:
  - se `opcoes.schema` for `true` (padrão), envia
    `response_format={"type": "json_schema", "json_schema": {"name": "resposta", "schema": schema, "strict": true}}`;
  - senão, `response_format={"type": "json_object"}`;
  - se o servidor recusar (HTTP 400 citando `response_format`), tenta uma vez sem `response_format`
    e guarda isso para as próximas chamadas. O pedido de JSON fica só no prompt, e a validação
    continua no cliente.
- Chave de API opcional: `chave_env` traz o **nome** de uma variável do `.env`, lida com
  `os.environ` e enviada em `Authorization: Bearer`. Nunca grave a chave no log nem no relatório.
- `verificar()`: `GET {url}/models` com timeout curto.
- Serve para LM Studio, servidor do llama.cpp, vLLM, LocalAI e Ollama no modo OpenAI
  (`http://localhost:11434/v1`).

### 3.4 Registro e configuração
- `provedores/__init__.py`: `PROVEDORES = {"ollama": "...:ProvedorOllama", "openai_compativel": "...:ProvedorOpenAICompativel", "falso": "...:ProvedorFalso"}`, mais `criar_provedor(config)`. Nome inválido gera erro claro listando os válidos.
- `config/bot.json` passa a aceitar:

```json
"llm": {
  "ativo": true,
  "provedor": "ollama",
  "modelo": "gemma4:12b",
  "url": "http://localhost:11434",
  "timeout": 45,
  "opcoes": { "pensar": false }
}
```

  Exemplo com outro servidor:

```json
"llm": { "ativo": true, "provedor": "openai_compativel", "modelo": "qwen3-8b",
         "url": "http://localhost:1234/v1", "timeout": 45, "chave_env": "", "opcoes": {} }
```

- **Compatibilidade:** sem `provedor`, vale `"ollama"`; `host` é aceito como sinônimo de `url`.
  O `bot.json` atual tem de continuar funcionando sem mudança.
- `config.config_llm()` passa a devolver também `provedor`, `url`, `opcoes` e `chave_env`.
  A prioridade continua: variável de ambiente > `bot.json` > padrão. Variáveis novas:
  `LLM_PROVEDOR` e `LLM_URL`. `OLLAMA_HOST` e `OLLAMA_MODELO` continuam aceitas como sinônimos.
- `llm/configuracao.py`: `ConfiguracaoLLM` (dataclass imutável) montada a partir de `config_llm()`.

### 3.5 `ClienteLLM` agnóstico
- Recebe um `Provedor`, em vez de `host`/`modelo`.
- Cache, circuit breaker, estatísticas, validação do schema e `falhas_para_desligar`: exatamente
  como hoje.
- A validação com `validar_schema` acontece **sempre**, mesmo quando o provedor diz que respeita
  o schema.
- A chave do cache passa a incluir `provedor` e `modelo`. Trocar de modelo nunca reaproveita
  resposta de outro.
- O log ganha o provedor e o modelo, por exemplo `llm uso=desempate provedor=ollama
  modelo=gemma4:12b ok em 1234 ms`, ainda **sem** prompt.

### 3.6 Testes
- `tests/llm/provedores/test_contrato_provedor.py`, parametrizado por provedor:
  - sucesso;
  - timeout;
  - erro HTTP;
  - resposta que não é JSON;
  - `verificar()` falso quando o servidor não responde.
- Use um servidor HTTP local de teste, como o `JiraFalso` do `test_slack_simulado.py`, para o
  `openai_compativel`. Para o Ollama, use um módulo `ollama` falso via `monkeypatch`, como o teste
  atual já faz.
- O `openai_compativel` tem testes próprios:
  - envia `response_format` com o schema;
  - recua sem `response_format` quando recebe HTTP 400;
  - envia `Authorization` só quando `chave_env` aponta para uma variável existente;
  - nunca loga a chave.
- O `ollama` tem testes próprios:
  - `opcoes.pensar` controla o `think`;
  - o fallback do cliente antigo sem `think` continua.
- `tests/test_config_fluxos.py`:
  - o `bot.json` antigo (só `host`/`modelo`) continua válido;
  - `provedor` inválido dá erro claro.
- `test_ollama_real.py` (marcado `ollama`) continua passando quando o Ollama está rodando.

**Confira:**
- todos os testes passam;
- com o `config/bot.json` atual, o bot se comporta igual (mesmo provedor, mesmo modelo, `think` desligado);
- trocar `provedor`/`modelo`/`url` no `bot.json` muda o LLM **sem mudar código**.


---

## Parte 4 — Orquestrador do LLM e Slack mais limpo

### 4.1 `llm/orquestrador.py` (porta única)

```python
def ativo() -> bool                                   # LLM ligado e cliente disponível
def cliente() -> ClienteLLM | None                    # o do bot (singleton; recria se a config mudar)
def cliente_avulso(**sobrescritas) -> ClienteLLM      # benchmark/ferramentas: ignora "ativo", aceita provedor/modelo/timeout
def definir_cliente(c) / limpar()                     # testes
def desempatar(texto, candidatos, cliente=None)       # U1
def completar_parametros(texto, auto, brutos)         # U2 (era extrair_faltantes)
def detectar_dois_pedidos(texto, fluxo_a, fluxo_b)    # U3
def resumir_para_admin(texto)                         # U4
def classificar(texto, fluxos, cliente=None)          # usado por algoritmos/llm.py
```

- Cada função devolve `None` ou `{}` quando o LLM está desligado ou falha. Quem chama não precisa
  saber nada do cliente.
- `algoritmos/hibrido.py`, `bm25.py` e `llm.py` usam só o orquestrador. O parâmetro `cliente`
  dos algoritmos continua existindo, para o benchmark e os testes injetarem um cliente.
- `ferramentas/_comum.py` e o benchmark usam `cliente_avulso()`.
- `benchmark.py` ganha `--llm-provedor`, `--llm-modelo` e `--llm-url`, que sobrescrevem só naquela
  execução, para comparar modelos. O relatório mostra provedor e modelo.

### 4.2 Slack
- `slack/app.py` fica só com `iniciar_slack()`: valida a configuração, cria o `App`, registra os
  handlers e sobe o Socket Mode.
- `slack/fluxo_mensagem.py` e `slack/acoes.py` recebem as funções que hoje estão aninhadas.
  Elas viram funções de módulo que recebem `app`/`client` e o que mais precisarem. O cache de
  usuários do Slack vira um objeto pequeno, em vez de variável de fechamento.
- O comportamento, os textos, os botões, os `action_id` e as linhas de log não mudam.
- `tests/slack/test_slack_simulado.py` passa **sem mudar nenhuma expectativa**.

**Confira:**
- todos os testes passam;
- `grep -rn "obter_cliente\|ClienteLLM(" helpjira` só encontra resultados dentro de `llm/`.


---

## Parte 5 — Comandos no `main.py` e arquivos antigos

1. `main.py` ganha subcomandos, mantendo os atuais:

```
python main.py                         sobe o bot
python main.py --testar "..."          (como hoje)
python main.py --autoteste             (como hoje)
python main.py verificar-dados [--fluxos ... --dados ...]
python main.py ajustar --fluxos ... --validacao ... [--metodos ...]
python main.py benchmark --fluxos ... --dados ... [--metodos ...] [--llm-provedor ... --llm-modelo ...]
python main.py ferramenta exportar-duvidosas|sugerir-exemplos|rascunho-fluxo [...]
```

   Os subcomandos só repassam os argumentos para o `main()` de cada módulo. Os módulos continuam
   executáveis com `python -m`.
2. Mova `bot_antigo.py` e `config/fluxos.backup.json` para `arquivo/`, mais o
   `arquivo/LEIAME.md`. Confira que nada importa esses arquivos.
3. Teste novo: cada subcomando responde ao `--help` sem erro.


---

## Parte 6 — Documentação e entrega

1. **`AGENTS.md`:**
   - mapa novo das pastas e as dependências sem ciclos;
   - "como adicionar um algoritmo", com o caminho novo;
   - **"como adicionar um provedor de LLM"**: implementar o `Provedor`, registrar em `PROVEDORES`
     e entrar no `test_contrato_provedor`;
   - os comandos novos;
   - os princípios de LLM, agora com "o LLM só é chamado pelo `llm/orquestrador.py`".
2. **`README.md`:**
   - o bloco `llm` novo do `bot.json` e um exemplo por provedor;
   - como trocar de modelo, por exemplo outro modelo no Ollama ou o LM Studio;
   - comandos novos;
   - a nota sobre dados:
     - provedores locais mantêm a mensagem na máquina;
     - qualquer `url` fora da máquina precisa de aprovação e das regras de dados da empresa.
3. **`.env.example`:** `LLM_PROVEDOR`, `LLM_URL` e um exemplo de `chave_env` (só o nome).
4. **Resumo final para o usuário:**
   - o que mudou de lugar;
   - o que saiu;
   - como trocar de modelo;
   - números que provam que nada mudou: testes, autoteste e F1 sem LLM;
   - próximos passos.

### Entrega
Apresente o resumo e a árvore final. Se o usuário tiver o Ollama rodando, peça que rode
`python main.py benchmark --fluxos config/fluxos_itsm.json --dados dados/avaliacao/itsm_teste2.jsonl --metodos hibrido`
e confira que o `hibrido + LLM` continua com F1 próximo de 0,846. O LLM com temperatura 0 pode
variar pouco entre execuções.

---

## Apêndice A — Riscos e mitigação

| Risco | Mitigação |
|---|---|
| Mudar comportamento sem perceber durante a mudança de lugar | snapshot do `atual` + benchmark sem LLM com os F1 exatos + simulação do Slack sem mudar expectativa |
| Import circular entre `classificacao` e `llm` | Algoritmos só importam `llm/orquestrador`; o orquestrador nunca importa `classificacao` |
| Outro provedor que não respeita JSON Schema | Validação sempre no cliente + recuo para `json_object`/sem `response_format` + contagem de falhas |
| Cache devolver resposta de outro modelo | Provedor e modelo entram na chave do cache |
| Vazar chave de API | Só o **nome** da variável fica na configuração; valor nunca vai para log ou relatório (teste) |
| Mandar mensagem para servidor fora da máquina sem perceber | O README avisa; o log da subida mostra `provedor` e `url` do LLM |