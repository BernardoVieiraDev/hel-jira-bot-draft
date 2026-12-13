# Help Jira — bot de Slack com automações do Jira

O bot lê as mensagens de um canal do Slack, descobre o assunto, responde na thread e, se o
assunto tiver uma automação ligada, chama uma regra do Jira Automation com os dados da
mensagem (card, matrícula, data…).

## Como rodar

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env            # Mac/Linux: cp .env.example .env  — e preencha
python main.py --autoteste        # confere o classificador
python main.py                    # sobe o bot
```

Outros comandos:

```bash
python main.py --testar "preciso reprocessar o SD-1"    # mostra o que o bot faria (não dispara)
python main.py --disparar "preciso reprocessar o SD-1"  # dispara de verdade no Jira
pip install -r requirements-dev.txt && python -m pytest  # testes
```

## Dependências

`requirements.txt` traz `slack_bolt` (o bot), `scikit-learn` (estratégias de classificação
além da original e o benchmark) e `ollama` (cliente do LLM local, opcional). O classificador
padrão (`atual`) funciona mesmo sem `scikit-learn` e `ollama` instalados.

## Classificação: arquivo de fluxos e estratégia

Tudo o que não é segredo fica em **`config/bot.json`** (os segredos continuam no `.env`):

```json
{
  "fluxos_arquivo": "config/fluxos_itsm.json",
  "classificador": "hibrido",
  "llm": {"ativo": true, "host": "http://localhost:11434", "modelo": "gemma4:12b", "timeout": 45}
}
```

| Campo | Para quê |
|---|---|
| `fluxos_arquivo` | arquivo de fluxos (`config/fluxos.json` = o antigo; `config/fluxos_itsm.json` = 40 tópicos) |
| `classificador` | `atual`, `tfidf_logreg`, `tfidf_svm`, `bm25`, `knn`, `hibrido`, `llm` |
| `llm.ativo` | `true` liga os usos de LLM no bot |
| `llm.host`, `llm.modelo`, `llm.timeout` | servidor do Ollama, modelo e limite em segundos (estourou → segue sem LLM) |

Configuração atual: `hibrido` + LLM (Ollama, `gemma4:12b`) + `fluxos_itsm.json`, o melhor
resultado do teste (detalhes em `docs/RESULTADOS_CLASSIFICACAO.md`). O Ollama precisa estar rodando;
se não estiver, o bot segue sem LLM. Para voltar ao comportamento original: `"fluxos_arquivo":
"config/fluxos.json"` e `"classificador": "atual"`. Sem o `config/bot.json`, vale o original.

Prioridade, se houver conflito: opção do `main.py` (`--fluxos`/`--classificador`, só naquela
execução) > variável de ambiente com o mesmo nome em maiúsculas (`FLUXOS_ARQUIVO`, `CLASSIFICADOR`,
`LLM_ATIVO`, `OLLAMA_HOST`, `OLLAMA_MODELO`, `LLM_TIMEOUT`) > `config/bot.json` > padrão.

Para testar outra combinação só numa execução:

```bash
python main.py --testar "o card foi cancelado sozinho" --classificador hibrido --fluxos config/fluxos_itsm.json
```

Trocar `fluxos_arquivo` ou `classificador` pede reiniciar o bot (o bloco `llm` vale na hora). Mudanças **dentro** do arquivo
de fluxos continuam valendo sozinhas (o classificador retreina sem derrubar o bot).

Com qualquer estratégia que não seja a `atual`, quando o bot não tem certeza ele responde
"Nenhuma das opções" com botões **"Você quis dizer…?"** (os 3 assuntos mais prováveis).

Os parâmetros e limiares de cada estratégia ficam em `config/classificacao.json`, gerado pelo
ajuste. O resultado da comparação está em `docs/resultados/`. Para refazer:

```bash
python -m helpjira.classificacao.avaliar --verificar-dados
python -m helpjira.classificacao.ajuste --fluxos config/fluxos_itsm.json --validacao dados/avaliacao/itsm_validacao.jsonl
python -m helpjira.classificacao.avaliar --fluxos config/fluxos_itsm.json --dados dados/avaliacao/itsm_teste.jsonl
```

## LLM local (Ollama) — opcional

1. Instale o Ollama (https://ollama.com/download) e baixe o modelo: `ollama pull gemma4:12b`.
2. Deixe o Ollama rodando (`ollama serve`, ou o aplicativo aberto).
3. No `config/bot.json`: `"llm": {"ativo": true, ...}` (e, se precisar, `host`, `modelo`, `timeout`).
4. Confira: `python -m pytest -m ollama -s` (mostra a latência real).

O LLM só entra em poucos pontos e **nunca decide sozinho uma ação**: desempata a classificação
quando o modelo está em dúvida (só com `CLASSIFICADOR=hibrido`), sugere parâmetros que a
mensagem tinha por extenso (a pessoa sempre confirma antes de executar), confirma mensagens com
dois pedidos e resume mensagens longas para o admin. Se o Ollama cair ou demorar, o bot segue sem
ele (e se desliga sozinho por 5 minutos depois de 3 falhas seguidas).

> **Dados:** o Ollama roda na sua máquina, então a mensagem não sai dela. Mesmo assim o bot manda
> ao LLM só a mensagem (com e-mails, tokens e links mascarados) e os assuntos candidatos, e não
> grava o prompt no log. **Antes de usar em produção, valide com as regras de tratamento de dados
> da empresa.**

Ferramentas de manutenção (geram arquivos em `dados/revisao/` para revisão humana; nunca alteram
os fluxos sozinhas):

```bash
python -m helpjira.ferramentas.exportar_duvidosas --dias 7      # mensagens com dúvida, do log, para rotular
python -m helpjira.ferramentas.sugerir_exemplos --fluxo <id> --n 20
python -m helpjira.ferramentas.rascunho_fluxo "descrição do novo tópico"
```

## Estrutura

```
main.py                 arquivo principal (comandos acima)
helpjira/               código do bot
  config.py             .env, constantes e log
  texto.py              normalização do texto
  fluxos.py             lê e recarrega o arquivo de fluxos
  classificacao/        estratégias de classificação, ajuste e benchmark
  classificador.py      atalho de compatibilidade (classificar() antigo)
  llm/                  cliente do Ollama e os usos de LLM no bot
  ferramentas/          ferramentas de manutenção (terminal)
  parametros.py         modos e parâmetros das automações
  jira.py               chama o webhook e busca a conta do Jira
  pedidos.py            pedidos esperando confirmação/aprovação
  slack/mensagens.py    mensagens, botões e formulário
  slack/app.py          recebe mensagens e cliques do Slack
config/fluxos.json      fluxos e automações (edite aqui; o bot recarrega sozinho)
config/fluxos_itsm.json 40 tópicos de ITSM e governança (escolha com FLUXOS_ARQUIVO)
config/classificacao.json parâmetros ajustados das estratégias (gerado pelo ajuste)
dados/avaliacao/        conjuntos de validação e de teste
docs/resultados/        relatórios do benchmark
tests/                  testes (pytest)
logs/bot.log            log do bot
```

## Adicionar uma automação

1. No Jira, crie uma regra com o gatilho **Incoming webhook** (rodando nas issues enviadas
   no webhook). Copie a URL e o segredo.
2. No arquivo de fluxos (`config/fluxos.json` ou o de `FLUXOS_ARQUIVO`), no fluxo desejado, adicione o bloco `automacao` com a URL,
   o nome do segredo (`token_env`), o `modo` e os `parametros`.
3. No `.env`, adicione `NOME_DO_TOKEN=segredo`.

Não precisa reiniciar o bot. Na regra do Jira, use `{{webhookData.card}}`,
`{{webhookData.<parametro>}}`, `{{webhookData.usuario_jira}}` (para Reporter) etc.
O formato completo está no `AGENTS.md`.

### Modos

- `automatico`: roda na hora.
- `perguntar`: quem pediu confirma com um botão.
- `admin`: vai para o canal de administradores (`SLACK_ADMIN_CHANNEL_ID`); só quem está em
  `SLACK_ADMIN_IDS` aprova ou recusa.

## Configuração do app do Slack

- Socket Mode ligado; App-Level Token (`xapp-…`) com `connections:write`.
- Escopos do bot: `channels:history`, `groups:history`, `chat:write`, `users:read`,
  `users:read.email`.
- Eventos: `message.channels`, `message.groups`. Interatividade ligada.
- Convide o bot para o canal do bot e para o canal de admins (`/invite @Help Jira`).
- Depois de mudar escopos, reinstale o app no workspace.
