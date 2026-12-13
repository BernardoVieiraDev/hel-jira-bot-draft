"""
Configuração do bot: caminhos, leitura do .env, constantes e log.

- O .env fica na raiz do projeto e é lido ao importar este módulo.
- atualizar_env() relê o .env quando ele muda (para segredos novos valerem sem reiniciar).
- Variáveis já definidas no terminal têm prioridade sobre o .env.
"""
import json
import logging
import logging.handlers
import os

log = logging.getLogger(__name__)

# Pastas e arquivos (tudo relativo à raiz do projeto, um nível acima desta pasta).
PASTA = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARQUIVO_ENV = os.path.join(PASTA, ".env")
ARQUIVO_FLUXOS_PADRAO = os.path.join(PASTA, "config", "fluxos.json")
PASTA_LOGS = os.path.join(PASTA, "logs")

# Variáveis que já existiam no ambiente antes do .env: nunca são sobrescritas por ele.
_VARS_DO_SISTEMA = set(os.environ)
_mtime_env = None


def carregar_env(caminho=None):
    """
    Lê um arquivo .env simples (CHAVE=valor por linha) e coloca os valores em os.environ.
    Feito só com a biblioteca padrão, para não adicionar dependências.
    - Linhas vazias e começadas com # são ignoradas; aceita prefixo "export ".
    - Aspas simples ou duplas em volta do valor são removidas.
    - Variáveis já definidas no terminal têm prioridade e NÃO são sobrescritas.
    - Pode ser chamada de novo: valores alterados no .env passam a valer.
    """
    caminho = caminho or ARQUIVO_ENV
    if not os.path.isfile(caminho):
        return
    with open(caminho, encoding="utf-8") as arq:
        for linha in arq:
            linha = linha.strip()
            if not linha or linha.startswith("#") or "=" not in linha:
                continue
            if linha.startswith("export "):
                linha = linha[len("export "):]
            chave, valor = linha.split("=", 1)
            chave, valor = chave.strip(), valor.strip()
            if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "\"'":
                valor = valor[1:-1]
            if chave not in _VARS_DO_SISTEMA:
                os.environ[chave] = valor


def atualizar_env():
    """Relê o .env se ele mudou desde a última leitura."""
    global _mtime_env
    try:
        mtime = os.path.getmtime(ARQUIVO_ENV)
    except OSError:
        mtime = None
    if mtime != _mtime_env:
        if _mtime_env is not None:
            log.info(".env alterado: recarregando variáveis")
        carregar_env()
        _mtime_env = mtime


# Carrega o .env (se existir) antes de ler as variáveis.
atualizar_env()


def caminho_do_projeto(caminho):
    """Caminho absoluto: relativo à raiz do projeto (ex.: config/fluxos_itsm.json) ou já absoluto."""
    caminho = os.path.expanduser(caminho.strip())
    return caminho if os.path.isabs(caminho) else os.path.normpath(os.path.join(PASTA, caminho))


# ---------------------------------------------------------------------------
# Configuração do bot que NÃO é segredo: config/bot.json (versionado)
# ---------------------------------------------------------------------------
# Escolhe o arquivo de fluxos, a estratégia de classificação e o LLM. Exemplo:
#   {"fluxos_arquivo": "config/fluxos_itsm.json", "classificador": "bm25",
#    "llm": {"ativo": false, "host": "http://localhost:11434", "modelo": "gemma4:12b", "timeout": 15}}
# Ordem de prioridade: opção do main.py (--fluxos/--classificador, só naquela execução) >
# variável de ambiente (terminal ou .env, se alguém definir) > config/bot.json > padrão.
# Sem o arquivo, vale o comportamento original (config/fluxos.json + "atual", LLM desligado).
ARQUIVO_CONFIG_BOT = os.path.join(PASTA, "config", "bot.json")
_cache_bot = {"mtime": None, "dados": {}}


def config_bot():
    """Conteúdo do config/bot.json ({} se não existir). Relido quando o arquivo muda."""
    try:
        mtime = os.path.getmtime(ARQUIVO_CONFIG_BOT)
    except OSError:
        _cache_bot.update(mtime=None, dados={})
        return {}
    if mtime != _cache_bot["mtime"]:
        try:
            with open(ARQUIVO_CONFIG_BOT, encoding="utf-8") as arq:
                dados = json.load(arq)
            if not isinstance(dados, dict):
                raise ValueError("deve ser um objeto { ... }")
        except ValueError as e:
            if _cache_bot["mtime"] is None:
                raise RuntimeError(f"config/bot.json inválido: {e}")
            log.error("config/bot.json com erro, mantendo a versão anterior: %s", e)
            _cache_bot["mtime"] = mtime
            return _cache_bot["dados"]
        _cache_bot.update(mtime=mtime, dados=dados)
    return _cache_bot["dados"]


def _escolher(variavel, chave_arquivo, padrao):
    """Valor de uma opção: variável de ambiente > config/bot.json > padrão."""
    valor = os.environ.get(variavel, "").strip()
    if valor:
        return valor
    valor = config_bot().get(chave_arquivo)
    return str(valor).strip() if valor not in (None, "") else padrao


# Arquivo de fluxos que o bot usa. Lido na subida: para trocar de arquivo, reinicie
# (mudanças DENTRO do arquivo de fluxos continuam valendo sozinhas).
def arquivo_fluxos_do_ambiente(valor=None):
    """Caminho do arquivo de fluxos: `valor` dado, ou FLUXOS_ARQUIVO / bot.json; vazio = padrão."""
    if valor is None:
        valor = _escolher("FLUXOS_ARQUIVO", "fluxos_arquivo", "")
    return caminho_do_projeto(valor.strip() or ARQUIVO_FLUXOS_PADRAO)


ARQUIVO_FLUXOS = arquivo_fluxos_do_ambiente()

# Estratégia de classificação (padrão "atual", o algoritmo original). Lida na subida.
CLASSIFICADOR = _escolher("CLASSIFICADOR", "classificador", "atual")

# Parâmetros e limiares escolhidos no ajuste, por arquivo de fluxos (gerado pelo ajuste).
ARQUIVO_CLASSIFICACAO = os.path.join(PASTA, "config", "classificacao.json")


def config_llm():
    """
    Configuração do LLM local (Ollama), lida na hora (mudanças valem sem reiniciar).
    Vem do bloco "llm" do config/bot.json; as variáveis LLM_ATIVO, OLLAMA_HOST, OLLAMA_MODELO
    e LLM_TIMEOUT, se definidas, têm prioridade. Padrões: desligado, http://localhost:11434,
    gemma4:12b, 15 s (estourou -> o bot segue sem LLM).
    """
    atualizar_env()
    arquivo = config_bot().get("llm") or {}
    ativo_env = os.environ.get("LLM_ATIVO", "").strip()
    ativo = ativo_env == "1" if ativo_env else bool(arquivo.get("ativo", False))
    try:
        timeout = float(os.environ.get("LLM_TIMEOUT", "").strip() or arquivo.get("timeout") or 15)
    except (TypeError, ValueError):
        timeout = 15.0
    return {
        "ativo": ativo,
        "host": os.environ.get("OLLAMA_HOST", "").strip() or arquivo.get("host") or "http://localhost:11434",
        "modelo": os.environ.get("OLLAMA_MODELO", "").strip() or arquivo.get("modelo") or "gemma4:12b",
        "timeout": timeout,
    }


# Nota mínima na etapa de exemplos para que um fluxo seja escolhido.
LIMIAR_EXEMPLOS = 0.35

# Resposta enviada quando nenhum fluxo é identificado ("Nenhuma das opções").
RESPOSTA_PADRAO = (
    "Não consegui identificar o assunto da sua mensagem. "
    "Pode detalhar o problema e informar a chave do card (ex.: SD-1234)?"
)

# Tempo máximo (segundos) esperando o Jira responder (webhook e busca de usuário).
TIMEOUT_WEBHOOK = 15

# Quanto tempo guardar o e-mail/conta do Jira de cada pessoa antes de buscar de novo.
VALIDADE_CACHE_USUARIO = 60 * 60  # segundos

# Quanto tempo um pedido esperando confirmação/aprovação continua válido.
VALIDADE_PEDIDO = 24 * 60 * 60  # segundos

# Tokens e canal do Slack (validados só ao subir o bot).
SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN")
SLACK_APP_TOKEN = os.environ.get("SLACK_APP_TOKEN")
SLACK_CHANNEL_ID = os.environ.get("SLACK_CHANNEL_ID")


def canal_admin():
    """Canal onde aparecem os pedidos do modo "admin" (SLACK_ADMIN_CHANNEL_ID). Lido na hora."""
    atualizar_env()
    return os.environ.get("SLACK_ADMIN_CHANNEL_ID", "").strip()


def ids_admin():
    """IDs de quem pode aprovar (SLACK_ADMIN_IDS, separados por vírgula). Vazio = qualquer membro do canal."""
    atualizar_env()
    return {x.strip() for x in os.environ.get("SLACK_ADMIN_IDS", "").split(",") if x.strip()}


def configurar_log():
    """Log no terminal e em logs/bot.log (gira ao passar de 1 MB). Chamado pelo main.py."""
    os.makedirs(PASTA_LOGS, exist_ok=True)
    formato = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    arquivo = logging.handlers.RotatingFileHandler(
        os.path.join(PASTA_LOGS, "bot.log"), maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    arquivo.setFormatter(logging.Formatter(formato))
    logging.basicConfig(level=logging.INFO, format=formato)
    logging.getLogger().addHandler(arquivo)
