# Plano de execução — Classificadores de mensagens e uso de LLM no HelpJira

> **Para a IA que vai executar este plano.** Leia este documento inteiro e o `AGENTS.md` da
> raiz antes de começar. Execute as fases **na ordem**. Ao fim de cada fase, rode
> `python -m pytest -q` e só avance com tudo verde. Nas fases marcadas com
> **⏸ CHECKPOINT**, pare, apresente o que foi pedido e espere a aprovação do usuário.
> Código, comentários, mensagens e documentos em **português**.

---

## 0. Contexto e objetivo

O HelpJira é um bot de Slack (Python, `slack_bolt`, Socket Mode). Ele lê mensagens de um
canal, classifica o assunto em um **fluxo** (`config/fluxos.json`), responde na thread e, se
o fluxo tiver automação, chama uma regra do Jira Automation por webhook. A estrutura atual
está descrita no `AGENTS.md`.

Hoje há **um** classificador (`helpjira/classificador.py`): palavra-chave por trecho, em que
vence a mais longa; senão, Jaccard + `difflib` com limiar 0.35. Ele é a **linha de base** e deve
continuar existindo **sem nenhuma mudança de comportamento**.

**Objetivos deste plano:**

1. Criar um **novo** arquivo de fluxos com **40 tópicos** de ITSM no Jira e Governança de TI,
   mais rico (mais exemplos, descrição). O `config/fluxos.json` atual **não pode ser apagado
   nem alterado**. A escolha de qual arquivo o bot usa deve ser **configurável**.
2. Separar a classificação numa pasta própria, com **padrão Strategy**, e implementar:
   `atual` (o de hoje), `tfidf_logreg`, `tfidf_svm`, `bm25`, `knn`, `hibrido` (proposto) e
   `llm` (só para comparação).
3. **Medir** todos com um protocolo justo e **escolher** o melhor para este caso, com relatório.
4. Usar **LLM local (Ollama)** onde ele agrega de verdade, em poucos pontos, com limites
   claros, na classificação e no resto do bot.

**Fora do escopo:** embeddings (descartados pelo usuário), serviços de LLM externos e
mudanças nas regras do Jira.

---

## 1. Regras para a execução

1. **Não quebre o que existe.** O bot com `CLASSIFICADOR=atual` e `config/fluxos.json` deve
   se comportar **exatamente** como hoje. Os testes atuais (`tests/`) continuam passando sem
   alteração de expectativa. `python main.py --autoteste` continua dando 6/6.
2. **Segredos:** não leia, não imprima e não altere o `.env`. Para conferir variáveis, veja
   só se a chave existe.
3. **Não dispare automações reais** (`--disparar` está proibido neste trabalho). Use
   `--testar` e os testes simulados.
4. **Dependências novas permitidas:** `scikit-learn` (que traz `numpy` e `scipy`) e `ollama`.
   BM25 deve ser implementado no próprio projeto (são cerca de 50 linhas), sem `rank_bm25`.
   Importe `sklearn` e `ollama` **só dentro** dos módulos que usam, para o classificador
   `atual` funcionar sem elas. Coloque as novas no `requirements.txt` e explique no README.
5. **Reprodutibilidade:** fixe `random_state=42` em tudo que for aleatório. LLM sempre com
   `temperature: 0`.
6. **Honestidade na avaliação:** o conjunto de **teste** só é usado **uma vez por método, no
   fim** (Fase 5/6). Ajustes de hiperparâmetros e limiares usam **validação cruzada** no
   treino e o conjunto de **validação**. Nunca ajuste nada olhando o teste.
7. **Mantenha o `AGENTS.md` e o `README.md` atualizados** ao final (Fase 9).

---

## 2. Visão da arquitetura final

```
config/
  fluxos.json                 ← ANTIGO (10 tópicos) — intocado
  fluxos_itsm.json            ← NOVO (40 tópicos)
  classificacao.json          ← limiares/hiperparâmetros escolhidos (gerado na Fase 5/6)
dados/
  avaliacao/
    itsm_validacao.jsonl      ← ajuste de limiares (nunca entra no treino)
    itsm_teste.jsonl          ← avaliação final (usado uma vez por método)
    legado_teste.jsonl        ← teste pequeno para o fluxos.json antigo
  revisao/                    ← mensagens de baixa confiança exportadas do log (Fase 8)
helpjira/
  classificacao/              ← NOVO pacote (Strategy)
    __init__.py               ← expõe obter_classificador(), Resultado
    base.py                   ← Resultado (dataclass) + Classificador (Protocol)
    preprocessamento.py       ← normalização para ML (usa texto.normalizar)
    registro.py               ← nome -> classe; escolha por config; recarga
    atual.py                  ← algoritmo de hoje, movido SEM mudança
    tfidf_logreg.py
    tfidf_svm.py
    bm25.py
    knn.py
    hibrido.py
    llm.py                    ← classificador só-LLM (comparação)
    avaliar.py                ← benchmark (CLI)
  llm/                        ← NOVO pacote (uso de LLM no bot)
    cliente.py                ← wrapper Ollama: JSON schema, timeout, cache, contador, desliga sozinho
    prompts.py                ← todos os prompts num lugar só
    desempate.py              ← escolhe entre top-k candidatos (usado pelo híbrido)
    extracao.py               ← extrai parâmetros que as regex não acharam
  classificador.py            ← vira um "atalho" de compatibilidade para classificacao.atual
tests/
  classificacao/
    test_contrato.py          ← mesmo contrato para TODAS as estratégias (parametrizado)
    test_atual.py             ← casos documentados (CASOS_AUTOTESTE)
    test_preprocessamento.py
    test_bm25.py
    test_hibrido.py           ← com LLM falso
    test_benchmark.py         ← marcado @pytest.mark.benchmark (opcional, mais lento)
  llm/
    test_cliente.py           ← com cliente falso (sem Ollama)
    test_extracao.py
    test_ollama_real.py       ← @pytest.mark.ollama, pulado se o Ollama não estiver rodando
docs/
  resultados/benchmark_AAAA-MM-DD.md   ← relatório gerado
```

**Configuração (variáveis no `.env`, todas opcionais, com padrão seguro):**

| Variável | Padrão | Uso |
|---|---|---|
| `FLUXOS_ARQUIVO` | `config/fluxos.json` | qual arquivo de fluxos o bot usa |
| `CLASSIFICADOR` | `atual` | `atual`, `tfidf_logreg`, `tfidf_svm`, `bm25`, `knn`, `hibrido`, `llm` |
| `LLM_ATIVO` | `0` | liga todos os usos de LLM no bot |
| `OLLAMA_HOST` | `http://localhost:11434` | servidor do Ollama |
| `OLLAMA_MODELO` | `gemma4:12b` | modelo |
| `LLM_TIMEOUT` | `15` | segundos; estourou → segue sem LLM |

CLI: `python main.py --testar "..." --classificador hibrido --fluxos config/fluxos_itsm.json`
(as flags sobrescrevem o `.env` só naquela execução).

---

## FASE 1 — Arquivo de fluxos configurável

**Tarefas**
1. Em `helpjira/config.py`: `ARQUIVO_FLUXOS` passa a vir de `FLUXOS_ARQUIVO` (caminho
   relativo à raiz do projeto ou absoluto), com padrão `config/fluxos.json`.
2. `fluxos.obter_fluxos()` continua igual (recarga por mtime), lendo o caminho configurado.
3. `main.py`: aceitar `--fluxos CAMINHO` e `--classificador NOME` (antes do comando),
   sobrescrevendo só naquela execução.
4. Logar na subida: `fluxos=<arquivo> (N fluxos) classificador=<nome>`.

**Aceite:** sem a variável, tudo igual a hoje. Com `FLUXOS_ARQUIVO` apontando para outro
arquivo, `--testar` usa o outro. Teste novo cobrindo os dois casos.

---

## FASE 2 — Novo `config/fluxos_itsm.json` (40 tópicos) e conjuntos de avaliação

### 2.1 Formato de cada tópico (compatível com o atual + campos novos opcionais)

```jsonc
{
  "id": "mudanca_emergencial",
  "categoria": "Mudanças",                       // NOVO (opcional)
  "titulo": "Mudança emergencial",
  "descricao": "Pedido de mudança urgente fora do fluxo normal do CAB para corrigir ou evitar impacto imediato em produção.",  // NOVO: usado pelo LLM e pela documentação; 1–2 frases objetivas
  "palavras": ["mudanca emergencial", "rdm emergencial", "gmud emergencial", "change emergencial"],
  "exemplos": [ "... no mínimo 20 frases ..." ],
  "resposta": "Texto que o bot responde (2–4 frases, com o que a pessoa deve informar).",
  "automacao": { ... }                           // só onde já existe hoje (ver 2.3)
}
```

- O carregamento (`fluxos.carregar_fluxos`) deve **aceitar** `categoria` e `descricao` sem
  exigir. Para os classificadores novos, `descricao` entra como texto extra do tópico.
- **`palavras`** são para o classificador `atual` (linha de base). Use poucas e específicas
  (3 a 8), evitando termos genéricos que batam em vários tópicos.
- **`exemplos`**: **no mínimo 20 por tópico** (800 no total). Devem variar:
  - comprimento: de 3 palavras até 40;
  - registro: formal, informal, gírias de TI ("vc", "pfv", "n consigo", "tá travado", "subir
    pra prod");
  - erros de digitação (cerca de 15%);
  - termos em inglês misturados ("change", "approval", "assignee", "deploy");
  - presença de chaves de card (`SD-1234`, `GMUD-88`, `IAC-2231`…);
  - perguntas e afirmações;
  - pelo menos 3 exemplos "difíceis", que usam vocabulário de um tópico vizinho.
- **`resposta`**: útil e específica (o que fazer e o que informar), sem prometer prazos.

### 2.2 Os 40 tópicos

Ids existentes foram mantidos onde o assunto é o mesmo, para continuidade. Os pares
**confundíveis** (marcados com ⚠) são de propósito: tornam o benchmark realista.

| # | id | Categoria | Assunto |
|---|---|---|---|
| 1 | `acesso_solicitacao` | Acessos | Pedir acesso a sistema, perfil ou grupo (⚠ com 2, 3, 5) |
| 2 | `acesso_sailpoint` | Acessos | Pedido feito no SailPoint/Gestão de Acessos que caiu errado ou travou |
| 3 | `acesso_revogacao` | Acessos | Remover acesso: desligamento, mudança de área, acesso indevido (⚠ com 1) |
| 4 | `acesso_recertificacao` | Acessos | Campanha de revisão/recertificação periódica de acessos |
| 5 | `acesso_privilegiado` | Acessos | Acesso administrativo/PAM, cofre de senhas, elevação temporária (⚠ com 1) |
| 6 | `senha_desbloqueio` | Acessos | Senha expirada, conta bloqueada, MFA/token |
| 7 | `aprovacao_dba` | Acessos | Acesso a banco de dados / aguardando DBA (já existe) |
| 8 | `acesso_jira_gdu` | Acessos | Licença/permissão no Jira ou Confluence, demandas GDU (já existe) |
| 9 | `segregacao_funcoes` | Acessos | Conflito de segregação de funções (SoD) num pedido de acesso |
| 10 | `aprovador_ferias` | Aprovações | Aprovador ausente/férias, delegação (já existe) |
| 11 | `aprovador_sem_permissao` | Aprovações | Aprovador não vê o card ou não consegue aprovar (já existe) (⚠ com 10) |
| 12 | `fluxo_gbd` | Aprovações | Aprovação de negócio / fluxo GBD (já existe) |
| 13 | `card_travado` | Andamento | Card parado, status não muda, automação não andou (substitui `iac_travado`, mais amplo) (⚠ com 14, 20) |
| 14 | `reprocessamento` | Andamento | Reprocessar card/integração (já existe, **com automação**) |
| 15 | `cancelado_automaticamente` | Andamento | Card cancelado sozinho (já existe) |
| 16 | `reabrir_chamado` | Andamento | Reabrir chamado resolvido/fechado indevidamente (⚠ com 17) |
| 17 | `concluir_card` | Andamento | Concluir/fechar card (já existe, **com automação**) |
| 18 | `virar_reporter` | Andamento | Mudar reporter para quem pediu (já existe, **com automação**) |
| 19 | `transferir_fila` | Andamento | Card na fila/grupo resolvedor errado, mudar responsável |
| 20 | `sla_prazo` | Andamento | Consulta de prazo, SLA estourado, cobrança de retorno (⚠ com 13) |
| 21 | `cards_gms_gct` | Andamento | Demandas das filas GMS/GCT (já existe) |
| 22 | `incidente_abertura` | Incidentes | Sistema fora do ar, erro em produção, abrir incidente (⚠ com 23, 24) |
| 23 | `incidente_escalonamento` | Incidentes | Aumentar prioridade, P1/P2, escalar, sala de crise |
| 24 | `problema_causa_raiz` | Incidentes | Problema recorrente, RCA, postmortem, gestão de problemas |
| 25 | `base_conhecimento` | Incidentes | Procurar ou criar artigo/procedimento na base de conhecimento |
| 26 | `mudanca_abertura` | Mudanças | Abrir RDM/GMUD normal, preencher campos (⚠ com 27, 28) |
| 27 | `mudanca_cab` | Mudanças | Pauta e aprovação do CAB, status da aprovação |
| 28 | `mudanca_emergencial` | Mudanças | Mudança emergencial fora do rito normal |
| 29 | `janela_congelamento` | Mudanças | Janela de mudança, congelamento (freeze), datas bloqueadas |
| 30 | `cmdb_itens_configuracao` | Ativos | CMDB, item de configuração, relacionamentos, dono do serviço |
| 31 | `licencas_software` | Ativos | Licença de software, renovação, falta de licença (⚠ com 8) |
| 32 | `equipamentos_hardware` | Ativos | Notebook, periférico, troca de equipamento |
| 33 | `politica_excecao` | Governança | Pedido de exceção a política de segurança/TI (⚠ com 34) |
| 34 | `risco_ti` | Governança | Registrar/avaliar risco de TI, plano de ação |
| 35 | `auditoria_evidencias` | Governança | Evidências para auditoria interna/externa, apontamentos |
| 36 | `lgpd_dados_pessoais` | Governança | Dados pessoais, LGPD, mascaramento, base de clientes |
| 37 | `fornecedores_terceiros` | Governança | Terceiros, contratos, acesso de fornecedor, due diligence |
| 38 | `jira_projeto_board` | Jira admin | Criar projeto, board, quadro, filtro compartilhado |
| 39 | `jira_workflow_campos` | Jira admin | Alterar workflow, campos, telas; pedir regra de automação nova |
| 40 | `jira_relatorios_dashboards` | Jira admin | JQL, dashboards, relatórios e indicadores de governança |

### 2.3 Automações no arquivo novo

Copie **exatamente** os blocos `automacao` de `reprocessamento`, `concluir_card` e
`virar_reporter` do `config/fluxos.json` atual: mesma URL, `token_env`, `modo` e
`parametros`. Não invente URLs. O exemplo desligado (`aprovador_ferias`, `webhook_url` vazio)
também pode ser copiado. Os demais tópicos ficam **sem** automação.

### 2.4 Conjuntos de avaliação (separados do treino)

Formato JSON Lines (um objeto por linha):

```json
{"texto": "a gmud de hoje a noite precisa passar no cab extraordinário, é urgente", "esperado": "mudanca_emergencial", "tipo": "parafrase"}
{"texto": "bom dia, alguém sabe se vai ter happy hour?", "esperado": null, "tipo": "fora_escopo"}
{"texto": "reabre o SD-55 e já sobe a prioridade pra P1", "esperados": ["reabrir_chamado", "incidente_escalonamento"], "tipo": "multi"}
```

- `esperado: null` significa **fora do escopo**: o bot deve responder "Nenhuma das opções".
- `tipo` ∈ `parafrase`, `curta`, `longa`, `erro_digitacao`, `com_card`, `vizinho_confundivel`,
  `fora_escopo`, `multi`.

| Arquivo | Conteúdo |
|---|---|
| `dados/avaliacao/itsm_validacao.jsonl` | 5 por tópico (200) + 40 fora do escopo + 10 multi |
| `dados/avaliacao/itsm_teste.jsonl` | 8 por tópico (320) + 60 fora do escopo + 20 multi |
| `dados/avaliacao/legado_teste.jsonl` | 5 por tópico do `fluxos.json` antigo (50) + 10 fora do escopo |

**Regras para escrever o teste e a validação** (evitar que o teste fique "fácil" por ter
sido escrito pelo mesmo autor dos exemplos):
- **Nenhuma** frase pode repetir ou quase repetir um exemplo de treino. Verifique com um
  script: similaridade `difflib` ≥ 0.85 com algum exemplo → reescreva.
- Escreva como um usuário real escreveria no Slack, **sem** copiar o vocabulário das
  `palavras` de propósito. Pelo menos 40% das frases não devem conter nenhuma palavra-chave
  do tópico.
- Os "fora do escopo" devem incluir coisas **perto** do domínio ("o wifi do andar caiu?",
  "qual o ramal do RH?", "obrigado, resolveu!", "alguém sabe usar macro no Excel?"), não só
  saudações.
- Inclua cerca de 15% de `vizinho_confundivel` (pares ⚠ da tabela).

**Script de verificação** (`python -m helpjira.classificacao.avaliar --verificar-dados`):
ids válidos, contagens por tópico, duplicatas, sobreposição com o treino e distribuição de
`tipo`. Deve passar antes do checkpoint.

### ⏸ CHECKPOINT 1 — pare e apresente ao usuário

- a lista final dos 40 tópicos (id, título, descrição);
- 3 tópicos completos à escolha (todos os campos);
- 20 linhas sorteadas do `itsm_teste.jsonl`;
- a saída do `--verificar-dados`.

Espere a aprovação. O usuário pode pedir para ajustar tópicos antes de seguir.

---

## FASE 3 — Pacote `helpjira/classificacao/` (Strategy) sem mudar comportamento

### 3.1 Contrato

```python
# base.py
from dataclasses import dataclass, field
from typing import Protocol

@dataclass
class Resultado:
    flow_id: str | None            # None = "Nenhuma das opções"
    confianca: float               # 0..1 dentro do método (comparável só no mesmo método)
    metodo: str                    # "atual", "tfidf_logreg", ...
    etapa: str                     # ex.: "palavra_chave", "exemplo", "modelo", "llm", "nenhuma"
    detalhe: str                   # explicação curta: palavra que bateu, exemplo mais parecido, etc.
    candidatos: list[tuple[str, float]] = field(default_factory=list)  # top-5 (id, pontuação)
    usou_llm: bool = False
    ms: float = 0.0                # tempo gasto

    def como_dict(self) -> dict:
        """Compatível com o dict antigo: flow_id, etapa, detalhe, nota (= confianca)."""

class Classificador(Protocol):
    nome: str
    def treinar(self, fluxos: list[dict]) -> None: ...
    def classificar(self, texto: str) -> Resultado: ...
```

### 3.2 Registro e escolha

- `registro.py`: `CLASSIFICADORES = {"atual": Atual, "tfidf_logreg": ..., ...}` e
  `criar(nome, **params)`.
- `obter_classificador()`: lê `CLASSIFICADOR` e os parâmetros de `config/classificacao.json`
  (se existir). **Treina** com `obter_fluxos()` e **retreina sozinho** quando a lista de fluxos
  muda (compare a identidade do objeto ou o mtime do arquivo). Treino com 40 × 20 exemplos
  deve levar menos de 2 s. Logar o tempo.
- Nome inválido → erro claro na subida, listando os nomes válidos.

### 3.3 Mover o algoritmo atual

- `classificacao/atual.py` recebe o código de `classificador.py` **sem alterar a lógica**.
  `treinar()` só guarda os fluxos; `classificar()` devolve `Resultado` com os mesmos
  `flow_id`/`etapa`/`detalhe`/`nota`.
- `helpjira/classificador.py` continua existindo e exportando `classificar` e
  `CASOS_AUTOTESTE` (compatibilidade), delegando para `obter_classificador()`.
- `slack/app.py` e `main.py` passam a usar `obter_classificador().classificar(texto)` e
  `.como_dict()` onde precisam do formato antigo. Logar `metodo`, `confianca`, top-3
  `candidatos`, `usou_llm` e `ms` na linha da mensagem.

**Aceite:** todos os testes antigos passam; `--autoteste` dá 6/6; a saída de `--testar` com
`atual` é **idêntica** à de antes para as mensagens de `tests/` e do `CASOS_AUTOTESTE`.
Escreva um teste de "saída idêntica" comparando com um snapshot gerado **antes** da mudança.

---

## FASE 4 — Implementar os métodos clássicos

### 4.1 Pré-processamento comum (`preprocessamento.py`)

1. `texto.normalizar()`, que já remove acentos e a formatação do Slack.
2. Chaves de card → token do prefixo: `SD-1234` → `card_sd`, `IAC-2231` → `card_iac`. O
   prefixo ajuda a classificar (GBD, GMS, IAC…) e o número só atrapalharia.
3. Números soltos → `0`.
4. Stopwords em português: lista própria e curta no módulo (artigos, preposições). **Não**
   remova "não", porque muda o sentido ("não consigo aprovar").
5. Para os vetorizadores, use **duas visões unidas** (`FeatureUnion`):
   - palavras: `TfidfVectorizer(analyzer="word", ngram_range=(1,2), sublinear_tf=True, min_df=1)`;
   - caracteres: `TfidfVectorizer(analyzer="char_wb", ngram_range=(3,5), sublinear_tf=True)`.
     Os n-gramas de caracteres dão robustez a erros de digitação e variações ("reprocessa",
     "reprocessamento").
6. Texto de treino de cada tópico = `exemplos` + `palavras` + `titulo` + `descricao`
   (cada um como uma amostra separada do tópico).

### 4.2 Métodos

| Nome | Como | Confiança / rejeição ("Nenhuma das opções") |
|---|---|---|
| `tfidf_logreg` | `LogisticRegression(class_weight="balanced", max_iter=2000)` | `max(predict_proba)`; rejeita abaixo do limiar `τ` |
| `tfidf_svm` | `LinearSVC(class_weight="balanced")` | margem: `top1 - top2` da `decision_function`, normalizada para 0..1 com sigmoide; rejeita abaixo de `τ`. Comparar com `CalibratedClassifierCV(cv=3)` se houver ≥ 3 exemplos por classe em cada dobra |
| `bm25` | BM25 Okapi próprio sobre tokens de palavra do pré-processamento; cada exemplo é um documento | pontuação do tópico = **máximo** dos seus documentos (testar também a soma dos top-3); confiança = `top1/(top1+top2)` e pontuação absoluta mínima; `detalhe` = o exemplo mais parecido |
| `knn` | `NearestNeighbors(metric="cosine")` sobre o TF-IDF (palavras + caracteres); voto ponderado por similaridade | confiança = fração ponderada do vencedor entre os k; rejeita se a similaridade do vizinho mais próximo for menor que `σ`; `detalhe` = o exemplo vizinho |

**Hiperparâmetros a testar** (validação cruzada estratificada de 5 dobras **só no treino**,
otimizando F1-macro):
- LR: `C ∈ {0.5, 1, 2, 5, 10}`;
- SVM: `C ∈ {0.1, 0.5, 1, 2}`;
- BM25: `k1 ∈ {1.2, 1.5, 2.0}`, `b ∈ {0.5, 0.75, 0.9}`, agregação `max` ou `soma_top3`;
- kNN: `k ∈ {1, 3, 5, 7}`;
- visões: só palavras, só caracteres, ou as duas.

**Limiares de rejeição** (`τ`, `σ`): escolhidos no **`itsm_validacao.jsonl`**, maximizando
F1-macro **com a restrição** de aceitação indevida de fora-do-escopo ≤ 5% (ver métricas).

Gravar os escolhidos em `config/classificacao.json`, por arquivo de fluxos:

```json
{"fluxos_itsm.json": {"tfidf_logreg": {"C": 2, "visoes": "palavras+caracteres", "tau": 0.42}, "...": {}}}
```

**Aceite:** `tests/classificacao/test_contrato.py` (parametrizado por estratégia) valida:
- `flow_id` sempre é um id válido ou `None`;
- texto vazio → `None`;
- determinismo (mesma entrada → mesma saída);
- `candidatos` ordenados;
- `ms > 0`;
- cada estratégia acerta pelo menos 90% dos seus **próprios** exemplos de treino (checagem de
  sanidade).

Testes do BM25 com um corpus mínimo calculado à mão.

---

## FASE 5 — Avaliação (benchmark)

### 5.1 Comando

```bash
python -m helpjira.classificacao.avaliar \
  --fluxos config/fluxos_itsm.json \
  --dados dados/avaliacao/itsm_teste.jsonl \
  --metodos atual,tfidf_logreg,tfidf_svm,bm25,knn,hibrido,llm \
  --saida docs/resultados/
```

Ele gera `benchmark_AAAA-MM-DD.md` (legível) e `.json` (números). Também roda com
`--fluxos config/fluxos.json --dados dados/avaliacao/legado_teste.jsonl`.

### 5.2 Métricas (por método)

| Métrica | Por que importa |
|---|---|
| **Acurácia** e **F1-macro** (só mensagens dentro do escopo) | qualidade geral, sem favorecer tópicos grandes |
| **Top-3 acurácia** | base para "Você quis dizer…?" e para o desempate por LLM |
| **Aceitação indevida (FAR)**: fora-do-escopo classificado como algum tópico | o bot responder besteira |
| **Rejeição indevida (FRR)**: dentro do escopo respondido como "Nenhuma das opções" | o bot não ajudar |
| **Disparo errado**: mensagem classificada num tópico **com automação** que não é o certo | **a métrica mais grave**: roda automação no Jira sem querer |
| Acerto por `tipo` (paráfrase, erro de digitação, vizinho confundível…) | onde cada método falha |
| Multi-assunto: % em que os dois esperados estão no top-3 | tratar mensagens com dois pedidos |
| **Pares mais confundidos** (top-10 da matriz de confusão) | guia para melhorar exemplos |
| Latência p50/p95 (ms) e tempo de treino | experiência e recarga |
| % de mensagens que chamaram o LLM | custo/latência do híbrido |

Calcular **intervalo de confiança de 95% por bootstrap** (1000 reamostragens) para F1-macro e
FAR. Com cerca de 400 mensagens de teste, diferenças menores que o intervalo **não** são
consideradas vitória.

### 5.3 Critério de escolha (definido ANTES de olhar o teste)

1. Eliminar métodos com **disparo errado > 1%** ou **FAR > 5%**.
2. Entre os restantes, maior **F1-macro**.
3. Empate estatístico (intervalos se sobrepõem): preferir **menos LLM**, depois **menor
   latência p95**, depois **mais explicável** (BM25/kNN mostram "parecida com o exemplo X").
4. O `atual` entra só como referência.

---

## FASE 6 — Híbrido proposto e LLM como classificador

### 6.1 `llm` (só-LLM, para comparação)

- Prompt com a lista dos tópicos (`id` + `titulo` + `descricao`, sem exemplos) e a mensagem.
- Saída com **JSON Schema** (`format=` do Ollama), `temperature: 0`:
  `{"flow_id": "<id ou null>", "confianca": "alta|media|baixa", "segundo_assunto": "<id ou null>"}`.
- Validar: `flow_id` fora da lista → tratar como `null`.
- Medir latência real com `gemma4:12b`. Se o Ollama não estiver disponível, o benchmark
  marca o método como "não avaliado" e segue.

### 6.2 `hibrido` (proposta)

A ideia: um **modelo rápido** decide a maioria das mensagens, um **segundo método
independente** confirma, e o **LLM só entra na zona cinzenta**, escolhendo entre poucos
candidatos.

```
mensagem
  │
  ├─► A = tfidf_logreg  (probabilidades)
  ├─► B = bm25          (ranking + exemplo mais parecido)
  │
  ├─ Fusão: pontuação(tópico) = w·P_A(tópico) + (1-w)·RRF_B(tópico)
  │         (RRF = reciprocal rank fusion, k=60; testar também média de rankings)
  │
  ├─ ALTA confiança: top1 ≥ τ_alto  E  A e B concordam no top1
  │     → responde top1                                     (sem LLM)
  │
  ├─ BAIXA confiança: top1 < τ_baixo
  │     → "Nenhuma das opções" + botões "Você quis dizer…?" com top-3   (sem LLM)
  │
  └─ ZONA CINZENTA: o resto (discordância ou pontuação intermediária)
        → LLM_ATIVO=1: llm/desempate.py recebe SÓ os top-4 candidatos (id+título+descrição)
                       e escolhe um ou "nenhum"; inválido/timeout → cai no caso BAIXA
        → LLM_ATIVO=0: trata como BAIXA (botões)
```

Ajustar `w ∈ {0.3, 0.5, 0.7}`, `τ_alto` e `τ_baixo` no **conjunto de validação**, com a
restrição extra de **LLM em ≤ 15% das mensagens**.

Avaliar e reportar **três variantes**, para justificar a escolha:
- **H1:** LR + BM25 sem LLM, com a zona cinzenta virando botões;
- **H2:** H1 + LLM na zona cinzenta;
- **H3:** SVM no lugar de LR (se o SVM ganhar na Fase 5).

O `hibrido` final é a melhor variante pelo critério 5.3. Hipóteses a confirmar ou derrubar com
os números:
- n-gramas de caracteres melhoram muito "erro de digitação";
- BM25 melhora "vizinho confundível" e a explicabilidade;
- o LLM melhora "multi" e "paráfrase" com pouco volume de chamadas.

### ⏸ CHECKPOINT 2 — pare e apresente o relatório do benchmark

Inclua:
- a tabela comparativa (todas as métricas, com intervalos);
- os 10 pares mais confundidos;
- 10 erros comentados do método vencedor;
- a recomendação de `CLASSIFICADOR` padrão para o `fluxos_itsm.json`;
- o custo do LLM (% de chamadas e latência).

**Não mude o padrão do bot** antes da aprovação.

---

## FASE 7 — LLM no resto do bot (poucos usos, com limites)

### 7.1 Princípios (valem para todo uso de LLM)

1. **Nunca decide sozinho uma ação.** O LLM sugere; a validação determinística (ids, JSON
   Schema, `validar_parametros`) e a confirmação do usuário ou do admin continuam
   obrigatórias. **Nenhuma automação é disparada só com base no LLM sem passar pelo
   formulário/confirmação.** Se a automação for `modo: automatico` e algum parâmetro veio do
   LLM, rebaixe para `perguntar` naquele pedido.
2. **Só quando o barato falhou:** a regex, o classificador ou o top-1 claro sempre vêm antes.
3. **Desligável e tolerante a falhas:** `LLM_ATIVO=0` desliga tudo. Timeout, erro de conexão
   ou JSON inválido → segue o caminho sem LLM, com log `WARNING`. Depois de 3 falhas seguidas,
   o cliente se desliga por 5 minutos (circuit breaker).
4. **Saída estruturada sempre** (`format=<JSON Schema>`), `temperature: 0`, cache por
   (prompt, mensagem normalizada) com 500 entradas.
5. **Dados:** o Ollama roda **local**, então a mensagem não sai da máquina. Mesmo assim:
   - mandar só o necessário (a mensagem e os candidatos);
   - nunca segredos, tokens ou e-mails;
   - logar só "usou LLM / tempo / resultado", **sem** o prompt completo;
   - deixar no README a nota de que é preciso validar com as regras de tratamento de dados da
     empresa antes de usar em produção.
6. **Medir:** contador de chamadas, latência e taxa de fallback no log, por uso.

### 7.2 `llm/cliente.py`

```python
from ollama import Client

class ClienteLLM:
    def __init__(self, host, modelo, timeout): self._c = Client(host=host, timeout=timeout) ...
    def json(self, sistema: str, usuario: str, schema: dict) -> dict | None:
        r = self._c.chat(model=self.modelo,
                         messages=[{"role": "system", "content": sistema},
                                   {"role": "user", "content": usuario}],
                         format=schema, options={"temperature": 0})
        # json.loads(r.message.content) + validação contra o schema; falha -> None
```

Para testes, crie um `ClienteLLMFalso` com respostas programadas (injeção de dependência).

### 7.3 Usos aprovados para implementar

| # | Uso | Quando dispara | O que o LLM faz | Saída validada por |
|---|---|---|---|---|
| U1 | **Desempate da classificação** | zona cinzenta do híbrido (ver 6.2) | escolhe 1 entre os top-4 ou "nenhum" | id ∈ candidatos |
| U2 | **Extração de parâmetros** | fluxo com automação, e um parâmetro **obrigatório** que a regex/extração não achou | lê a mensagem e preenche **só** os campos faltantes (ex.: matrícula escrita por extenso, data "semana que vem", motivo em texto livre) | `validar_parametros`; o valor só **pré-preenche o formulário**, nunca dispara direto |
| U3 | **Mensagem com dois pedidos** | o híbrido detecta dois tópicos fortes (os dois acima de `τ_alto`) ou o U1 aponta `segundo_assunto` | confirma se são dois pedidos e devolve um trecho de cada | o bot pergunta "Encontrei dois pedidos: A e B. Qual trato primeiro?" (botões) |
| U4 | **Resumo para o admin** | só no `modo: admin` e só se a mensagem tiver mais de 300 caracteres | uma linha de resumo + o pedido principal | texto curto (≤ 200 caracteres); a mensagem original continua visível |

**Não usar LLM** (melhor determinístico):
- a resposta do fluxo (texto fixo do JSON, auditável);
- "Você quis dizer…?" (vem do top-3, sem LLM);
- a decisão de disparar automação;
- a validação de card, data ou número;
- permissões.

### 7.4 Usos offline (ferramentas de manutenção, fora do bot)

| Comando | Para quê |
|---|---|
| `python -m helpjira.ferramentas.sugerir_exemplos --fluxo <id> --n 20` | gera frases candidatas para um tópico; grava em `dados/revisao/` para **revisão humana**; **nunca** escreve direto no `fluxos_*.json` |
| `python -m helpjira.ferramentas.exportar_duvidosas --dias 7` | lê `logs/bot.log`, junta as mensagens com baixa confiança ou "Nenhuma das opções" num CSV para rotular; opção `--pre-rotular-com-llm` sugere o tópico |
| `python -m helpjira.ferramentas.rascunho_fluxo "descrição do novo tópico"` | gera um rascunho de tópico (palavras, exemplos, resposta) para o humano revisar e colar |

Atenção: exemplos gerados por LLM **não** podem entrar nos conjuntos de **teste**/**validação**
(contaminaria a avaliação).

**Aceite da fase:**
- `tests/llm/` com cliente falso cobrindo: sucesso, JSON inválido, timeout, id fora da lista
  e circuit breaker;
- U2 nunca dispara sozinho (teste na simulação do Slack);
- `test_ollama_real.py` (marcado `ollama`) roda U1 e U2 de verdade quando o Ollama está
  disponível e mede a latência.

---

## FASE 8 — Integração no bot

1. `slack/app.py`: usar `obter_classificador()`.
   - Em "Nenhuma das opções" com top-3 disponível: mensagem padrão + botões **"Você quis
     dizer…?"** (os 3 títulos) + "Nenhum desses".
   - Clique num título: segue como se a mensagem tivesse sido classificada naquele fluxo
     (mesmo caminho de automação/modos de hoje). Só quem escreveu pode clicar.
   - Ligar U1–U4 conforme `LLM_ATIVO`.
2. Log por mensagem: `metodo`, `confianca`, `candidatos` (top-3), `usou_llm`, `ms`,
   `zona=alta|cinzenta|baixa`. É a base do `exportar_duvidosas`.
3. Recarga: mudou o `fluxos_*.json` → retreina sem derrubar o bot (o treino roda e só então
   troca o modelo, de forma atômica; se o treino falhar, mantém o anterior e loga `ERROR`).
4. Ampliar `tests/test_slack_simulado.py`:
   - com `CLASSIFICADOR=hibrido` e `FLUXOS_ARQUIVO` de teste;
   - botões "Você quis dizer";
   - U2 pré-preenchendo o formulário;
   - LLM falso com timeout (o bot continua funcionando).

**Aceite:** com o padrão (`atual` + `fluxos.json`), a simulação antiga passa sem mudanças.
Com `hibrido` + `fluxos_itsm.json` + LLM falso, os cenários novos passam.

---

## FASE 9 — Documentação e entrega

1. Atualizar o **`AGENTS.md`**:
   - mapa com os novos pacotes;
   - como adicionar uma estratégia nova (implementar o contrato, registrar, entrar no
     `test_contrato`);
   - a regra "o `atual` não muda; melhorias vão em estratégias novas";
   - comandos do benchmark;
   - princípios de LLM da seção 7.1.
2. Atualizar o **`README.md`**: novas variáveis, como trocar de classificador e de arquivo de
   fluxos, como instalar o Ollama e o modelo (`ollama pull gemma4:12b`), e a nota sobre dados.
3. `docs/resultados/benchmark_*.md` final.
4. Resumo final para o usuário:
   - o que foi feito;
   - a recomendação de configuração;
   - números principais;
   - limitações;
   - próximos passos (por exemplo, juntar mensagens reais do log para retreinar).

### ⏸ CHECKPOINT 3 — entrega

Apresente o resumo. Pergunte se pode trocar o padrão do `.env` para a configuração
recomendada (a IA **não** edita o `.env`; ela informa as linhas para o usuário colar).

---

## Apêndice A — Ordem de commits sugerida

1. `fluxos: arquivo configurável (FLUXOS_ARQUIVO, --fluxos)`
2. `dados: fluxos_itsm.json (40 tópicos) + conjuntos de avaliação`
3. `classificacao: pacote Strategy + atual movido sem mudança`
4. `classificacao: tfidf_logreg, tfidf_svm, bm25, knn`
5. `classificacao: avaliar.py + resultados`
6. `classificacao: hibrido + llm`
7. `llm: cliente, desempate, extração, resumo (com flags)`
8. `slack: integração, "Você quis dizer", logs`
9. `docs: AGENTS.md, README.md, relatório`

## Apêndice B — Riscos e mitigação

| Risco | Mitigação |
|---|---|
| Os dados de teste ficam parecidos demais com o treino (mesmo autor) e inflam os números | regras da seção 2.4, checagem de sobreposição e, depois, um teste com mensagens reais do log |
| 20 exemplos por tópico é pouco para ML | n-gramas de caracteres, `class_weight`, BM25 (funciona bem com poucos dados), validação cruzada, e o `exportar_duvidosas` para crescer a base |
| O LLM local é lento (12B na máquina do usuário) | só na zona cinzenta (≤ 15%), timeout, cache e circuit breaker; medir p95 real |
| O LLM inventa um id ou um valor | JSON Schema + validação contra a lista + nunca dispara sozinho |
| Disparo de automação errada | métrica "disparo errado" como eliminatória + modos `perguntar`/`admin` |
| Política de dados da empresa | Ollama local, mensagem mínima no prompt, sem log do prompt, nota explícita no README |
| Regressão no bot atual | padrão continua `atual` + `fluxos.json`; teste de saída idêntica; simulação do Slack |
