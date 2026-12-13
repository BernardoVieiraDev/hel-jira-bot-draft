"""
bot.py — Bot de Slack que classifica mensagens em fluxos, responde e (opcionalmente)
dispara uma automação do Jira ligada ao fluxo, passando parâmetros para ela.

Como funciona:
  1. Alguém escreve no canal.
  2. O bot descobre o fluxo (algoritmo simples: palavra-chave -> exemplos).
  3. Responde na thread com o texto do fluxo.
  4. Se o fluxo tiver uma automação do Jira:
     - tira da mensagem os parâmetros que a automação declara (card, matrícula, data...);
     - confere cada um (formato, projeto do card, campos obrigatórios);
     - conforme o "modo": roda direto, pede confirmação a quem pediu, ou manda para
       um canal de administradores, onde só admins aprovam ("Aprovar e executar"/"Recusar");
     - se faltar algo, o botão "Preencher dados" abre um formulário do Slack já preenchido
       com o que foi encontrado, e valida antes de enviar;
     - ao confirmar, chama o webhook da automação no Jira com os parâmetros.

Os fluxos ficam no arquivo fluxos.json (mesma pasta). Para adicionar ou mudar um fluxo,
uma automação ou os parâmetros dela, edite só o fluxos.json: o bot recarrega sozinho.

Uso:
  python bot.py                       -> sobe o bot no Slack (Socket Mode)
  python bot.py --testar "mensagem"   -> mostra fluxo e parâmetros encontrados (não dispara nada)
  python bot.py --disparar "mensagem" -> classifica e DISPARA a automação de verdade (teste sem Slack)
  python bot.py --autoteste           -> roda os casos de teste documentados

Execução:
  pip install -r requirements.txt
  cp .env.example .env      # e preencha os tokens no .env
  python bot.py --autoteste
  python bot.py

  O .env é lido da mesma pasta do bot.py. Variáveis já exportadas no terminal
  têm prioridade sobre as do .env. Não versione o .env (ele contém os tokens).

Configuração necessária no app do Slack (https://api.slack.com/apps):
  - Socket Mode ativado e um App-Level Token (xapp-...) com o escopo `connections:write`.
  - Bot Token Scopes: `chat:write` e `channels:history` (canal público)
    ou `groups:history` (canal privado).
  - Event Subscriptions -> Subscribe to bot events: `message.channels` (canal público)
    ou `message.groups` (canal privado).
  - Interactivity LIGADA (necessária para os botões e o formulário).
  - Adicionar o bot ao canal escolhido: `/invite @nome-do-bot`.

Automação no Jira (para cada fluxo que deve disparar algo):
  - Crie uma regra no Jira Automation com o gatilho "Incoming webhook".
  - Copie a URL para "webhook_url" do fluxo no fluxos.json.
  - Copie o segredo para o .env, numa variável com o nome indicado em "token_env".

Parâmetros (dentro de "automacao" no fluxos.json):
  "parametros": [
    {"nome": "card", "rotulo": "Chave do card", "tipo": "card", "projetos": ["SD"]},
    {"nome": "matricula", "rotulo": "Matrícula do substituto", "tipo": "numero",
     "regex": "matr[ií]cula\\\\D{0,3}(\\\\d+)"},
    {"nome": "prioridade", "rotulo": "Prioridade", "tipo": "opcoes", "opcoes": ["Alta", "Média", "Baixa"]},
    {"nome": "data", "rotulo": "Data", "tipo": "data", "obrigatorio": false},
    {"nome": "motivo", "rotulo": "Motivo", "tipo": "texto_longo", "obrigatorio": false}
  ]
  - tipo: card | texto | texto_longo | numero | opcoes | data   (padrão: texto)
  - obrigatorio: true/false (padrão: true)
  - regex: opcional; o primeiro grupo ( ) que casar na mensagem vira o valor
  - projetos: só para "card"; aceita apenas cards desses projetos
  - padrao: valor usado se nada for encontrado; ajuda: texto de dica no formulário
  "modo": como a automação roda (padrão: perguntar)
    - "automatico": roda direto, sem perguntar;
    - "perguntar":  quem pediu confirma com um botão;
    - "admin":      o pedido vai para o canal SLACK_ADMIN_CHANNEL_ID e só um admin
                    (SLACK_ADMIN_IDS, ou qualquer membro do canal se vazio) aprova ou recusa.
    Em qualquer modo, se faltar dado, quem pediu completa antes num formulário.

  Sem "parametros", a automação pede só o card (ou nada, se "precisa_card": false).

  Na regra do Jira, cada parâmetro chega como {{webhookData.<nome>}}
  (ex.: {{webhookData.matricula}}). Também chegam {{webhookData.card}} (primeiro card),
  {{webhookData.cards}}, {{webhookData.mensagem}}, {{webhookData.usuario}} (ID do Slack),
  {{webhookData.fluxo}} e, sobre quem pediu: {{webhookData.usuario_email}},
  {{webhookData.usuario_nome}} e {{webhookData.usuario_jira}} (accountId do Jira, para usar
  em Reporter/Assignee). No modo admin, {{webhookData.aprovado_por}} traz o ID do Slack do admin.
  Para o e-mail: escopos users:read e users:read.email no app do Slack.
  Para o accountId: JIRA_URL, JIRA_EMAIL e JIRA_API_TOKEN no .env. Os cards também vão em "issues", para a regra agir neles.
"""

# ---------------------------------------------------------------------------
# 1. Imports e configuração
# ---------------------------------------------------------------------------
import base64
import datetime
import difflib
import json
import logging
import logging.handlers
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid

try:
    from slack_bolt import App
    from slack_bolt.adapter.socket_mode import SocketModeHandler
except ImportError:  # permite usar --testar/--autoteste sem o slack_bolt instalado
    App = None
    SocketModeHandler = None

PASTA = os.path.dirname(os.path.abspath(__file__))
ARQUIVO_ENV = os.path.join(PASTA, ".env")
ARQUIVO_FLUXOS = os.path.join(PASTA, "fluxos.json")

# Variáveis que já existiam no ambiente antes do .env: nunca são sobrescritas por ele.
_VARS_DO_SISTEMA = set(os.environ)


def carregar_env(caminho=ARQUIVO_ENV):
    """
    Lê um arquivo .env simples (CHAVE=valor por linha) e coloca os valores em os.environ.
    Feito só com a biblioteca padrão, para não adicionar dependências.
    - Linhas vazias e começadas com # são ignoradas; aceita prefixo "export ".
    - Aspas simples ou duplas em volta do valor são removidas.
    - Variáveis já definidas no terminal têm prioridade e NÃO são sobrescritas.
    - Pode ser chamada de novo: valores alterados no .env passam a valer.
    """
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


# Carrega o .env (se existir, na mesma pasta do bot.py) antes de ler as variáveis.
carregar_env()

# Nota mínima na etapa de exemplos para que um fluxo seja escolhido.
LIMIAR_EXEMPLOS = 0.35

# Resposta enviada quando nenhum fluxo é identificado ("Nenhuma das opções").
RESPOSTA_PADRAO = (
    "Não consegui identificar o assunto da sua mensagem. "
    "Pode detalhar o problema e informar a chave do card (ex.: SD-1234)?"
)

# Tempo máximo (segundos) esperando o Jira responder ao webhook.
TIMEOUT_WEBHOOK = 15

# Tokens e canal, lidos de variáveis de ambiente (validados só ao subir o bot).
SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN")
SLACK_APP_TOKEN = os.environ.get("SLACK_APP_TOKEN")
SLACK_CHANNEL_ID = os.environ.get("SLACK_CHANNEL_ID")
# Para automações com "modo": "admin":
#   SLACK_ADMIN_CHANNEL_ID -> canal (de preferência privado) onde os pedidos de aprovação aparecem;
#   SLACK_ADMIN_IDS        -> IDs de quem pode aprovar, separados por vírgula (ex.: U0123,U0456).
#                             Se ficar vazio, qualquer pessoa do canal de admins pode aprovar.
# São lidos na hora de usar, então mudar no .env vale sem reiniciar.

# Log no terminal e também no arquivo bot.log (mesma pasta), que gira ao passar de 1 MB.
_formato_log = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_arquivo_log = logging.handlers.RotatingFileHandler(
    os.path.join(PASTA, "bot.log"), maxBytes=1_000_000, backupCount=3, encoding="utf-8"
)
_arquivo_log.setFormatter(logging.Formatter(_formato_log))
logging.basicConfig(level=logging.INFO, format=_formato_log)
logging.getLogger().addHandler(_arquivo_log)
log = logging.getLogger("bot")

# ---------------------------------------------------------------------------
# 2. Fluxos (lidos do fluxos.json e recarregados quando o arquivo muda)
# ---------------------------------------------------------------------------
_CAMPOS_OBRIGATORIOS = ("id", "titulo", "palavras", "exemplos", "resposta")

_cache_fluxos = []
_mtime_fluxos = None
_mtime_env = None


def carregar_fluxos(caminho=ARQUIVO_FLUXOS):
    """Lê e valida o fluxos.json. Levanta ValueError com mensagem clara se algo estiver errado."""
    try:
        with open(caminho, encoding="utf-8") as arq:
            dados = json.load(arq)
    except FileNotFoundError:
        raise ValueError(f"arquivo não encontrado: {caminho}")
    except json.JSONDecodeError as e:
        raise ValueError(f"JSON inválido em {os.path.basename(caminho)} (linha {e.lineno}): {e.msg}")

    if not isinstance(dados, list):
        raise ValueError("o fluxos.json deve ser uma lista [ ... ] de fluxos")
    ids = set()
    for i, fluxo in enumerate(dados, 1):
        if not isinstance(fluxo, dict):
            raise ValueError(f"fluxo nº {i} não é um objeto {{ ... }}")
        faltando = [c for c in _CAMPOS_OBRIGATORIOS if c not in fluxo]
        if faltando:
            raise ValueError(f"fluxo nº {i} ({fluxo.get('id', 'sem id')}) sem os campos: {', '.join(faltando)}")
        if fluxo["id"] in ids:
            raise ValueError(f"id repetido no fluxos.json: {fluxo['id']}")
        ids.add(fluxo["id"])
        validar_config_automacao(fluxo)
    return dados


def obter_fluxos():
    """
    Devolve a lista de fluxos atual. Se o fluxos.json (ou o .env) mudou desde a última
    leitura, recarrega. Se o arquivo novo estiver com erro, mantém a versão anterior.
    """
    global _cache_fluxos, _mtime_fluxos, _mtime_env

    # .env alterado -> relê (para pegar segredos de automações novas sem reiniciar).
    try:
        mtime_env = os.path.getmtime(ARQUIVO_ENV)
    except OSError:
        mtime_env = None
    if mtime_env != _mtime_env:
        if _mtime_env is not None:
            log.info(".env alterado: recarregando variáveis")
        carregar_env()
        _mtime_env = mtime_env

    try:
        mtime = os.path.getmtime(ARQUIVO_FLUXOS)
    except OSError:
        mtime = None
    if mtime != _mtime_fluxos:
        try:
            novos = carregar_fluxos()
        except ValueError as e:
            if not _cache_fluxos:
                raise
            log.error("fluxos.json com erro, mantendo a versão anterior: %s", e)
        else:
            if _mtime_fluxos is not None:
                log.info("fluxos.json recarregado: %d fluxos", len(novos))
            _cache_fluxos = novos
        _mtime_fluxos = mtime
    return _cache_fluxos


def fluxo_por_id(flow_id):
    for fluxo in obter_fluxos():
        if fluxo["id"] == flow_id:
            return fluxo
    return None


# ---------------------------------------------------------------------------
# 3. Funções do algoritmo
# ---------------------------------------------------------------------------

# Padrões da formatação do Slack.
_RE_MENCAO = re.compile(r"<[@#!][^>]*>")          # <@U123>, <#C123|canal>, <!here>
_RE_LINK_COM_TEXTO = re.compile(r"<[^>|]+\|([^>]*)>")  # <http://...|texto> -> texto
_RE_LINK_SEM_TEXTO = re.compile(r"<[^>]*>")       # <http://...> -> removido
_RE_EMOJI = re.compile(r":[a-z0-9_+\-]+:")        # :smile:, :+1:
_RE_ESPACOS = re.compile(r"\s+")


def normalizar(texto):
    """Normaliza mensagem, palavra-chave ou exemplo para comparação."""
    if not texto:
        return ""
    # 1. Minúsculas.
    texto = texto.lower()
    # 2. Remove acentos (decompõe e descarta caracteres combinantes).
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    # 3. Remove formatação do Slack: menções, links (mantendo o texto visível) e emojis.
    texto = _RE_MENCAO.sub(" ", texto)
    texto = _RE_LINK_COM_TEXTO.sub(r" \1 ", texto)
    texto = _RE_LINK_SEM_TEXTO.sub(" ", texto)
    texto = _RE_EMOJI.sub(" ", texto)
    # 4. Mantém só letras, números, espaços e hífen (o hífen é necessário para "iac-", "gbd-" etc.).
    texto = "".join(c if (c.isalnum() or c.isspace() or c == "-") else " " for c in texto)
    # 5. Colapsa espaços e remove das pontas.
    return _RE_ESPACOS.sub(" ", texto).strip()


def buscar_por_palavras(texto_norm, fluxos=None):
    """
    Etapa 1: busca de palavras-chave por trecho (substring).
    Retorna (fluxo, palavra) do vencedor ou (None, None) se nada bateu.
    Vence a palavra-chave mais longa; empate -> primeiro fluxo da lista.
    """
    fluxos = obter_fluxos() if fluxos is None else fluxos
    vencedor, palavra_vencedora = None, None
    for fluxo in fluxos:
        # Palavra-chave mais longa deste fluxo que aparece no texto.
        maior = None
        for palavra in fluxo["palavras"]:
            p = normalizar(palavra)
            if p and p in texto_norm:
                if maior is None or len(p) > len(maior):
                    maior = p
        # Só troca o vencedor se for estritamente mais longa (empate mantém o primeiro).
        if maior is not None and (palavra_vencedora is None or len(maior) > len(palavra_vencedora)):
            vencedor, palavra_vencedora = fluxo, maior
    return vencedor, palavra_vencedora


def _nota_par(mensagem, exemplo):
    """Média entre Jaccard de palavras e SequenceMatcher de letras."""
    a, b = set(mensagem.split()), set(exemplo.split())
    uniao = a | b
    palavras_em_comum = len(a & b) / len(uniao) if uniao else 0.0
    semelhanca_letras = difflib.SequenceMatcher(None, mensagem, exemplo).ratio()
    return (palavras_em_comum + semelhanca_letras) / 2


def buscar_por_exemplos(texto_norm, fluxos=None):
    """
    Etapa 2: compara a mensagem com todos os exemplos de todos os fluxos.
    Retorna (fluxo, exemplo, nota) com a maior nota; empate -> primeiro fluxo.
    Não aplica o limiar (isso é feito em classificar).
    """
    fluxos = obter_fluxos() if fluxos is None else fluxos
    melhor_fluxo, melhor_exemplo, melhor_nota = None, None, -1.0
    for fluxo in fluxos:
        nota_fluxo, exemplo_fluxo = -1.0, None
        for exemplo in fluxo["exemplos"]:
            ex = normalizar(exemplo)
            nota = _nota_par(texto_norm, ex)
            if nota > nota_fluxo:
                nota_fluxo, exemplo_fluxo = nota, ex
        if nota_fluxo > melhor_nota:
            melhor_fluxo, melhor_exemplo, melhor_nota = fluxo, exemplo_fluxo, nota_fluxo
    return melhor_fluxo, melhor_exemplo, max(melhor_nota, 0.0)


def classificar(texto):
    """Classifica uma mensagem (texto bruto) e retorna um dicionário com o resultado."""
    fluxos = obter_fluxos()
    texto_norm = normalizar(texto)

    # Etapa 1 — palavras-chave (resultado final se algo bater).
    fluxo, palavra = buscar_por_palavras(texto_norm, fluxos)
    if fluxo is not None:
        return {"flow_id": fluxo["id"], "etapa": "palavra_chave", "detalhe": palavra, "nota": 1.0}

    # Etapa 2 — exemplos.
    fluxo, exemplo, nota = buscar_por_exemplos(texto_norm, fluxos)
    if fluxo is not None and nota >= LIMIAR_EXEMPLOS:
        return {"flow_id": fluxo["id"], "etapa": "exemplo", "detalhe": exemplo, "nota": nota}

    # Nenhuma das opções (detalhe/nota mostram o exemplo mais próximo, para análise).
    return {"flow_id": None, "etapa": "nenhuma", "detalhe": exemplo, "nota": nota}




# ---------------------------------------------------------------------------
# 4. Automações do Jira: parâmetros
# ---------------------------------------------------------------------------
TIPOS_PARAMETRO = {"card", "texto", "texto_longo", "numero", "opcoes", "data"}

# Nomes que o bot já usa no corpo do webhook: um parâmetro não pode ter esses nomes.
NOMES_RESERVADOS = {
    "issues", "cards", "mensagem", "usuario", "canal", "fluxo", "parametros",
    "usuario_email", "usuario_nome", "usuario_jira", "aprovado_por",
}

_RE_NOME_PARAM = re.compile(r"^[a-z_][a-z0-9_]*$")
_RE_CARD = re.compile(r"\b([A-Za-z][A-Za-z0-9]{1,9}-\d+)\b")   # SD-4410, IAC-2231...
_RE_CARD_EXATO = re.compile(r"^[A-Z][A-Z0-9]{1,9}-\d+$")
_RE_DATA_BR = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")    # 25/12/2026
_RE_DATA_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")          # 2026-12-25 (formulário)


def extrair_cards(texto):
    """Devolve as chaves de card encontradas na mensagem, em maiúsculas e sem repetição."""
    cards = []
    for c in _RE_CARD.findall(texto or ""):
        c = c.upper()
        if c not in cards:
            cards.append(c)
    return cards


def automacao_do_fluxo(fluxo):
    """Devolve a configuração de automação do fluxo, ou None se ele não tiver uma (ou estiver sem URL)."""
    if not fluxo:
        return None
    auto = fluxo.get("automacao")
    if not auto or not str(auto.get("webhook_url", "")).strip():
        return None
    return auto


def parametros_da_automacao(auto):
    """Lista de parâmetros que a automação pede. Sem "parametros", vale o comportamento antigo."""
    if not auto:
        return []
    if "parametros" in auto:
        return auto["parametros"]
    if auto.get("precisa_card", True):
        return [{"nome": "card", "rotulo": "Chave do card", "tipo": "card"}]
    return []


MODOS = ("automatico", "perguntar", "admin")


def modo_da_automacao(auto):
    """
    Como a automação roda:
      automatico -> roda direto, sem perguntar;
      perguntar  -> a pessoa que pediu confirma com um botão;
      admin      -> vai para o canal de administradores e só um admin aprova.
    Sem "modo", vale o antigo "confirmar" (true = perguntar, false = automatico).
    """
    if not auto:
        return "perguntar"
    if auto.get("modo"):
        return auto["modo"]
    return "perguntar" if auto.get("confirmar", True) else "automatico"


def validar_config_automacao(fluxo):
    """Confere o bloco "automacao" de um fluxo. Levanta ValueError com mensagem clara."""
    auto = fluxo.get("automacao")
    if auto is None:
        return
    onde = f"fluxo {fluxo['id']}"
    if not isinstance(auto, dict):
        raise ValueError(f"{onde}: \"automacao\" deve ser um objeto {{ ... }}")
    if auto.get("modo") is not None and auto["modo"] not in MODOS:
        raise ValueError(f"{onde}: \"modo\" inválido ({auto['modo']}); use {', '.join(MODOS)}")
    params = auto.get("parametros", [])
    if not isinstance(params, list):
        raise ValueError(f"{onde}: \"parametros\" deve ser uma lista [ ... ]")
    nomes = set()
    for p in params:
        nome = p.get("nome", "") if isinstance(p, dict) else ""
        if not _RE_NOME_PARAM.match(nome):
            raise ValueError(f"{onde}: parâmetro com nome inválido ({nome!r}); use letras minúsculas, números e _")
        if nome in NOMES_RESERVADOS:
            raise ValueError(f"{onde}: o nome de parâmetro {nome!r} é reservado pelo bot")
        if nome in nomes:
            raise ValueError(f"{onde}: parâmetro repetido: {nome}")
        nomes.add(nome)
        tipo = p.get("tipo", "texto")
        if tipo not in TIPOS_PARAMETRO:
            raise ValueError(f"{onde}: parâmetro {nome} com tipo inválido ({tipo}); use {', '.join(sorted(TIPOS_PARAMETRO))}")
        if tipo == "opcoes" and not p.get("opcoes"):
            raise ValueError(f"{onde}: parâmetro {nome} é do tipo opcoes, mas não tem a lista \"opcoes\"")
        if p.get("regex"):
            try:
                re.compile(p["regex"])
            except re.error as e:
                raise ValueError(f"{onde}: regex inválida no parâmetro {nome}: {e}")


def extrair_parametros(auto, texto):
    """
    Procura na mensagem o valor de cada parâmetro da automação.
    Devolve {nome: valor} com texto bruto ("" quando não achou); a validação vem depois.
    """
    texto = texto or ""
    cards = extrair_cards(texto)
    usados = set()  # para dois parâmetros de card não pegarem a mesma chave
    valores = {}
    for p in parametros_da_automacao(auto):
        tipo = p.get("tipo", "texto")
        valor = ""
        if p.get("regex"):
            m = re.search(p["regex"], texto, re.IGNORECASE)
            if m:
                valor = m.group(1) if m.groups() else m.group(0)
        elif tipo == "card":
            projetos = {x.upper() for x in p.get("projetos", [])}
            livres = [c for c in cards if c not in usados]
            certos = [c for c in livres if not projetos or c.split("-")[0] in projetos]
            # Sem card do projeto certo, usa o primeiro que houver: a validação
            # mostra "precisa ser do projeto X" em vez de "campo obrigatório".
            escolhido = (certos or livres or [""])[0]
            if escolhido:
                valor = escolhido
                usados.add(escolhido)
        elif tipo == "data":
            m = _RE_DATA_BR.search(texto)
            if m:
                valor = m.group(0)
        elif tipo == "opcoes":
            texto_norm = normalizar(texto)
            for op in p["opcoes"]:
                if re.search(r"\b" + re.escape(normalizar(op)) + r"\b", texto_norm):
                    valor = op
                    break
        if not valor and p.get("padrao") is not None:
            valor = str(p["padrao"])
        valores[p["nome"]] = (valor or "").strip()
    return valores


def validar_parametro(p, valor):
    """Confere e padroniza um valor. Devolve (valor_padronizado, mensagem_de_erro_ou_None)."""
    v = (valor or "").strip()
    if not v:
        return "", ("Campo obrigatório." if p.get("obrigatorio", True) else None)

    tipo = p.get("tipo", "texto")
    if tipo == "card":
        v = v.upper()
        if not _RE_CARD_EXATO.match(v):
            return v, "Use o formato PROJETO-123 (ex.: SD-1234)."
        projetos = [x.upper() for x in p.get("projetos", [])]
        if projetos and v.split("-")[0] not in projetos:
            return v, f"O card precisa ser do projeto {' ou '.join(projetos)}."
    elif tipo == "numero":
        try:
            float(v.replace(",", "."))
        except ValueError:
            return v, "Digite só números."
    elif tipo == "opcoes":
        por_nome = {normalizar(op): op for op in p["opcoes"]}
        if normalizar(v) not in por_nome:
            return v, "Escolha uma das opções: " + ", ".join(p["opcoes"]) + "."
        v = por_nome[normalizar(v)]
    elif tipo == "data":
        m_iso, m_br = _RE_DATA_ISO.match(v), _RE_DATA_BR.fullmatch(v)
        try:
            if m_iso:
                d = datetime.date(int(m_iso[1]), int(m_iso[2]), int(m_iso[3]))
            elif m_br:
                d = datetime.date(int(m_br[3]), int(m_br[2]), int(m_br[1]))
            else:
                raise ValueError
        except ValueError:
            return v, "Use uma data válida no formato dd/mm/aaaa."
        v = d.isoformat()  # o Jira entende AAAA-MM-DD
    return v, None


def validar_parametros(auto, valores):
    """Valida todos os parâmetros. Devolve (valores_padronizados, {nome: erro})."""
    finais, erros = {}, {}
    for p in parametros_da_automacao(auto):
        v, erro = validar_parametro(p, valores.get(p["nome"], ""))
        finais[p["nome"]] = v
        if erro:
            erros[p["nome"]] = erro
    return finais, erros


def disparar_automacao(fluxo, valores, mensagem="", usuario="", canal="", extras=None):
    """
    Chama o webhook da automação do fluxo no Jira com os parâmetros já validados.
    Retorna (ok, detalhe). O detalhe é técnico: vai para o log, não para o canal.
    Atenção: o Jira pode responder 200 mesmo se a regra não rodar (ex.: segredo errado);
    confira o audit log da regra nos testes.
    """
    auto = automacao_do_fluxo(fluxo)
    if auto is None:
        return False, "fluxo sem automação configurada"

    obter_fluxos()  # garante que o .env mais recente foi lido
    token_env = auto.get("token_env", "")
    token = os.environ.get(token_env, "") if token_env else ""
    if token_env and not token:
        return False, f"segredo não encontrado: defina {token_env} no .env"

    cards = [
        valores[p["nome"]]
        for p in parametros_da_automacao(auto)
        if p.get("tipo") == "card" and valores.get(p["nome"])
    ]
    corpo = {
        "card": cards[0] if cards else "",
        **valores,                 # cada parâmetro vira {{webhookData.<nome>}}
        "parametros": valores,     # todos juntos, se a regra preferir
        "issues": cards,           # permite a regra agir direto nesses cards
        "cards": cards,
        "mensagem": mensagem,
        "usuario": usuario,
        "canal": canal,
        "fluxo": fluxo["id"],
        # Quem pediu (preenchidos pelo bot quando possível; vazios se não conseguir):
        "usuario_email": "",   # e-mail do Slack
        "usuario_nome": "",    # nome no Slack
        "usuario_jira": "",    # accountId no Jira -> use em Reporter/Assignee
        "aprovado_por": "",    # ID do Slack do admin que aprovou (modo admin)
    }
    corpo.update(extras or {})
    cabecalhos = {"Content-Type": "application/json"}
    if token:
        cabecalhos["X-Automation-Webhook-Token"] = token

    req = urllib.request.Request(
        auto["webhook_url"].strip(),
        data=json.dumps(corpo).encode("utf-8"),
        headers=cabecalhos,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_WEBHOOK) as resp:
            return True, f"HTTP {resp.status}"
    except urllib.error.HTTPError as e:
        corpo_erro = e.read().decode("utf-8", "replace")[:300]
        return False, f"HTTP {e.code}: {corpo_erro}"
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return False, f"falha de conexão: {e}"


# Busca da conta do Jira pelo e-mail (para preencher Reporter/Assignee na regra).
# Precisa no .env: JIRA_URL (ex.: https://suaempresa.atlassian.net), JIRA_EMAIL e JIRA_API_TOKEN
# (token criado em https://id.atlassian.com/manage-profile/security/api-tokens).
# Sem isso, "usuario_jira" vai vazio e o resto funciona normalmente.
_cache_contas_jira = {}  # email -> (accountId, quando)
VALIDADE_CACHE_USUARIO = 60 * 60  # segundos


def buscar_conta_jira(email):
    """Devolve o accountId do Jira para o e-mail, ou "" se não achar ou não estiver configurado."""
    email = (email or "").strip().lower()
    if not email:
        return ""
    obter_fluxos()  # relê o .env se mudou
    url = os.environ.get("JIRA_URL", "").strip().rstrip("/")
    login = os.environ.get("JIRA_EMAIL", "").strip()
    token = os.environ.get("JIRA_API_TOKEN", "").strip()
    if not (url and login and token):
        return ""
    em_cache = _cache_contas_jira.get(email)
    if em_cache and time.time() - em_cache[1] < VALIDADE_CACHE_USUARIO:
        return em_cache[0]

    credencial = base64.b64encode(f"{login}:{token}".encode()).decode()
    req = urllib.request.Request(
        f"{url}/rest/api/3/user/search?query={urllib.parse.quote(email)}",
        headers={"Authorization": f"Basic {credencial}", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_WEBHOOK) as resp:
            contas = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        log.warning("Não consegui buscar a conta do Jira de %s: %s", email, e)
        return ""
    # Prefere a conta cujo e-mail bate exatamente; senão, a única encontrada.
    exatas = [c for c in contas if (c.get("emailAddress") or "").lower() == email]
    escolhida = exatas[0] if exatas else (contas[0] if len(contas) == 1 else None)
    account_id = (escolhida or {}).get("accountId", "")
    if not account_id:
        log.warning("Nenhuma conta do Jira encontrada para %s", email)
    _cache_contas_jira[email] = (account_id, time.time())
    return account_id


# ---------------------------------------------------------------------------
# 5. Pedidos pendentes (aguardando confirmação ou formulário)
# ---------------------------------------------------------------------------
# Os dados do pedido ficam aqui na memória; o botão leva só um id curto.
# Se o bot reiniciar, pedidos pendentes expiram e a pessoa precisa mandar a mensagem de novo.
VALIDADE_PEDIDO = 24 * 60 * 60  # segundos

_pendentes = {}
_trava_pendentes = threading.Lock()


def criar_pendente(dados):
    agora = time.time()
    with _trava_pendentes:
        for pid in [k for k, v in _pendentes.items() if agora - v["criado"] > VALIDADE_PEDIDO]:
            del _pendentes[pid]
        pid = uuid.uuid4().hex[:16]
        _pendentes[pid] = {**dados, "criado": agora}
    return pid


def obter_pendente(pid):
    with _trava_pendentes:
        return _pendentes.get(pid)


def retirar_pendente(pid):
    """Remove e devolve o pedido. Só a primeira chamada recebe o pedido (evita disparo duplo)."""
    with _trava_pendentes:
        return _pendentes.pop(pid, None)


# ---------------------------------------------------------------------------
# 6. Montagem das mensagens e do formulário
# ---------------------------------------------------------------------------
def montar_resposta(resultado):
    """Monta o texto enviado ao Slack a partir do resultado de classificar()."""
    fluxo = fluxo_por_id(resultado["flow_id"])
    if fluxo is None:
        return RESPOSTA_PADRAO
    return cabecalho_fluxo(fluxo)


def cabecalho_fluxo(fluxo):
    return f"*{fluxo['titulo']}*\n{fluxo['resposta']}" if fluxo else RESPOSTA_PADRAO


def rotulo(p):
    return p.get("rotulo") or p["nome"]


def resumo_parametros(auto, valores, erros=None):
    """Lista "• Rótulo: valor" para mostrar no Slack."""
    erros = erros or {}
    linhas = []
    for p in parametros_da_automacao(auto):
        nome = p["nome"]
        if nome in erros:
            valor = f"_{valores.get(nome) or 'faltando'}_ :warning: {erros[nome]}"
        else:
            valor = valores.get(nome) or "_(vazio)_"
        linhas.append(f"• {rotulo(p)}: {valor}")
    return "\n".join(linhas)


def com_resumo(texto, auto, valores, erros=None):
    """Acrescenta o resumo dos parâmetros ao texto, se a automação tiver parâmetros."""
    if parametros_da_automacao(auto):
        return texto + "\n" + resumo_parametros(auto, valores, erros)
    return texto


def montar_pergunta(fluxo, valores):
    """Pergunta de confirmação. Aceita {titulo}, {cards} e {nome_do_parametro} no texto."""
    auto = automacao_do_fluxo(fluxo) or {}
    cards = [valores[p["nome"]] for p in parametros_da_automacao(auto)
             if p.get("tipo") == "card" and valores.get(p["nome"])]
    texto = auto.get("pergunta") or "Quer que eu execute a automação *{titulo}*?"
    texto = texto.replace("{titulo}", fluxo["titulo"]).replace("{cards}", ", ".join(cards) or "este pedido")
    for nome, valor in valores.items():
        texto = texto.replace("{" + nome + "}", valor or "")
    return texto


def _botao(texto, action_id, valor, estilo=None):
    b = {"type": "button", "action_id": action_id, "text": {"type": "plain_text", "text": texto}, "value": valor}
    if estilo:
        b["style"] = estilo
    return b


def _secao(texto):
    return {"type": "section", "text": {"type": "mrkdwn", "text": texto}}


def blocos_pedido(fluxo, valores, erros, pid):
    """Mensagem para quem pediu: resposta do fluxo + resumo dos parâmetros + botões."""
    auto = automacao_do_fluxo(fluxo)
    tem_parametros = bool(parametros_da_automacao(auto))

    if erros:
        acao = "enviar seu pedido para aprovação" if modo_da_automacao(auto) == "admin" else "executar a automação"
        texto = f"Para eu {acao}, faltam ou estão incorretas algumas informações:"
        botoes = [_botao("Preencher dados", "auto_editar", pid, "primary"), _botao("Cancelar", "auto_cancelar", pid)]
    else:
        texto = montar_pergunta(fluxo, valores)
        botoes = [_botao("Sim, executar", "auto_executar", pid, "primary")]
        if tem_parametros:
            botoes.append(_botao("Editar dados", "auto_editar", pid))
        botoes.append(_botao("Cancelar", "auto_cancelar", pid))

    return [
        _secao(cabecalho_fluxo(fluxo)),
        _secao(com_resumo(texto, auto, valores, erros)),
        {"type": "actions", "elements": botoes},
    ]


def blocos_admin(fluxo, pedido, valores, pid):
    """Mensagem no canal de administradores, com Aprovar / Editar / Recusar."""
    auto = automacao_do_fluxo(fluxo)
    trecho = (pedido.get("texto") or "").replace("\n", " ")[:300]
    texto = (
        f":lock: *Pedido aguardando aprovação: {fluxo['titulo']}*\n"
        f"Pedido por <@{pedido['solicitante']}> em <#{pedido['canal']}>\n"
        f"> {trecho}"
    )
    botoes = [_botao("Aprovar e executar", "auto_executar", pid, "primary")]
    if parametros_da_automacao(auto):
        botoes.append(_botao("Editar dados", "auto_editar", pid))
    botoes.append(_botao("Recusar", "auto_recusar", pid, "danger"))
    return [_secao(com_resumo(texto, auto, valores)), {"type": "actions", "elements": botoes}]


def montar_formulario(fluxo, valores, pid, botao_enviar="Executar"):
    """Formulário (modal) do Slack com um campo por parâmetro, já preenchido com o que foi achado."""
    auto = automacao_do_fluxo(fluxo)
    blocos = [_secao(f"*{fluxo['titulo']}*\nConfira os dados e clique em {botao_enviar}.")]
    for p in parametros_da_automacao(auto):
        tipo, nome = p.get("tipo", "texto"), p["nome"]
        atual = valores.get(nome, "")
        if tipo == "opcoes":
            opcoes = [{"text": {"type": "plain_text", "text": op[:75]}, "value": op[:150]} for op in p["opcoes"]]
            elemento = {"type": "static_select", "action_id": "v", "options": opcoes}
            escolhida = [o for o in opcoes if o["value"] == atual]
            if escolhida:
                elemento["initial_option"] = escolhida[0]
        elif tipo == "data":
            elemento = {"type": "datepicker", "action_id": "v"}
            v, erro = validar_parametro({**p, "obrigatorio": False}, atual)
            if v and not erro:
                elemento["initial_date"] = v
        else:
            elemento = {"type": "plain_text_input", "action_id": "v", "multiline": tipo == "texto_longo"}
            if tipo == "card":
                elemento["placeholder"] = {"type": "plain_text", "text": "ex.: SD-1234"}
            if atual:
                elemento["initial_value"] = atual
        bloco = {
            "type": "input",
            "block_id": "p_" + nome,
            "optional": not p.get("obrigatorio", True),
            "label": {"type": "plain_text", "text": rotulo(p)[:2000]},
            "element": elemento,
        }
        if p.get("ajuda"):
            bloco["hint"] = {"type": "plain_text", "text": p["ajuda"][:2000]}
        blocos.append(bloco)
    return {
        "type": "modal",
        "callback_id": "auto_formulario",
        "private_metadata": pid,
        "title": {"type": "plain_text", "text": "Automação"},
        "submit": {"type": "plain_text", "text": botao_enviar[:24]},
        "close": {"type": "plain_text", "text": "Voltar"},
        "blocks": blocos,
    }


def ler_formulario(auto, view):
    """Lê os valores digitados no formulário."""
    estado = view.get("state", {}).get("values", {})
    valores = {}
    for p in parametros_da_automacao(auto):
        campo = estado.get("p_" + p["nome"], {}).get("v", {})
        valores[p["nome"]] = (
            campo.get("value")
            or (campo.get("selected_option") or {}).get("value")
            or campo.get("selected_date")
            or ""
        )
    return valores


def texto_resultado(ok):
    if ok:
        return ":white_check_mark: Pedido enviado ao Jira."
    return ":x: Não consegui acionar a automação agora. Tente de novo em alguns minutos ou avise o time de suporte."


def canal_admin():
    obter_fluxos()  # relê o .env se ele mudou
    return os.environ.get("SLACK_ADMIN_CHANNEL_ID", "").strip()


def eh_admin(usuario):
    """Sem lista em SLACK_ADMIN_IDS, quem está no canal de admins (e vê o botão) pode aprovar."""
    obter_fluxos()
    ids = {x.strip() for x in os.environ.get("SLACK_ADMIN_IDS", "").split(",") if x.strip()}
    return not ids or usuario in ids


# ---------------------------------------------------------------------------
# 7. Integração com o Slack
# ---------------------------------------------------------------------------
# Estados de um pedido pendente:
#   "usuario" -> esperando quem pediu (confirmar ou preencher dados);
#   "admin"   -> esperando um administrador aprovar ou recusar.
def iniciar_slack():
    """Sobe o bot em Socket Mode, ouvindo só o canal SLACK_CHANNEL_ID."""
    faltando = [
        nome
        for nome, valor in (
            ("SLACK_BOT_TOKEN", SLACK_BOT_TOKEN),
            ("SLACK_APP_TOKEN", SLACK_APP_TOKEN),
            ("SLACK_CHANNEL_ID", SLACK_CHANNEL_ID),
        )
        if not valor
    ]
    if faltando:
        sys.exit("Erro: defina as variáveis de ambiente: " + ", ".join(faltando))
    if App is None:
        sys.exit("Erro: slack_bolt não está instalado. Rode: pip install -r requirements.txt")
    try:
        fluxos = obter_fluxos()
    except ValueError as e:
        sys.exit(f"Erro no fluxos.json: {e}")
    log.info("%d fluxos carregados de %s", len(fluxos), os.path.basename(ARQUIVO_FLUXOS))
    if any(modo_da_automacao(automacao_do_fluxo(f)) == "admin" for f in fluxos if automacao_do_fluxo(f)) \
            and not canal_admin():
        log.warning("Há automações com modo 'admin', mas SLACK_ADMIN_CHANNEL_ID não está definido no .env")

    app = App(token=SLACK_BOT_TOKEN)
    cache_usuarios = {}  # ID do Slack -> (dados, quando)
    avisou_escopo = []

    def dados_do_usuario(uid):
        """E-mail e nome do Slack + accountId do Jira de quem pediu (com cache de 1 hora)."""
        em_cache = cache_usuarios.get(uid)
        if em_cache and time.time() - em_cache[1] < VALIDADE_CACHE_USUARIO:
            return em_cache[0]
        email = nome = ""
        try:
            perfil = app.client.users_info(user=uid)["user"]
            email = perfil.get("profile", {}).get("email", "") or ""
            nome = perfil.get("real_name") or perfil.get("name") or ""
            if not email and not avisou_escopo:
                avisou_escopo.append(1)
                log.warning("O Slack não devolveu o e-mail: adicione o escopo users:read.email ao app e reinstale")
        except Exception as e:
            if not avisou_escopo:
                avisou_escopo.append(1)
                log.warning("Não consegui ler o perfil no Slack (escopos users:read e users:read.email?): %s", e)
        dados = {"usuario_email": email, "usuario_nome": nome, "usuario_jira": buscar_conta_jira(email)}
        cache_usuarios[uid] = (dados, time.time())
        return dados

    # ---- ações comuns -------------------------------------------------------
    def executar(fluxo, valores, pedido, aprovado_por=None):
        """Dispara a automação e registra no log quem pediu (e quem aprovou)."""
        extras = dados_do_usuario(pedido["solicitante"])
        extras = {**extras, "aprovado_por": aprovado_por or ""}
        ok, detalhe = disparar_automacao(fluxo, valores, pedido["texto"], pedido["solicitante"], pedido["canal"], extras)
        log.info(
            "automacao fluxo=%s usuario=%s email=%s jira=%s aprovado_por=%s parametros=%s ok=%s %s",
            fluxo["id"], pedido["solicitante"], extras["usuario_email"] or "-", extras["usuario_jira"] or "-",
            aprovado_por or "-", valores, ok, detalhe,
        )
        return ok

    def atualizar(client, canal, ts, blocos, texto):
        if canal and ts:
            client.chat_update(channel=canal, ts=ts, text=texto, blocks=blocos)

    def avisar(client, canal, usuario, texto, thread_ts=None):
        """Mensagem que só a pessoa vê."""
        client.chat_postEphemeral(channel=canal, user=usuario, thread_ts=thread_ts, text=texto)

    def finalizar(client, pedido, fluxo, valores, rodape, decidido_por=None, avisar_solicitante=False):
        """Troca as mensagens com botões (da pessoa e dos admins) pela versão final, sem botões."""
        auto = automacao_do_fluxo(fluxo)
        if decidido_por:
            rodape += f"\nDecidido por <@{decidido_por}>."
        atualizar(
            client, pedido["canal"], pedido.get("msg_ts"),
            [_secao(cabecalho_fluxo(fluxo)), _secao(com_resumo(rodape, auto, valores))], rodape,
        )
        if pedido.get("admin_ts"):
            atualizar(
                client, pedido["admin_canal"], pedido["admin_ts"],
                [_secao(com_resumo(f"*{fluxo['titulo']}* — pedido de <@{pedido['solicitante']}>\n{rodape}", auto, valores))],
                rodape,
            )
        if avisar_solicitante:  # resposta na thread para notificar quem pediu
            client.chat_postMessage(
                channel=pedido["canal"], thread_ts=pedido["thread_ts"],
                text=f"<@{pedido['solicitante']}> {rodape}",
            )

    def enviar_para_admin(client, pid, pedido, fluxo, valores):
        """Publica o pedido no canal de administradores e avisa quem pediu."""
        auto = automacao_do_fluxo(fluxo)
        canal_adm = canal_admin()
        if not canal_adm:
            retirar_pendente(pid)
            log.error("automacao fluxo=%s precisa de aprovação, mas SLACK_ADMIN_CHANNEL_ID não está definido", fluxo["id"])
            finalizar(client, pedido, fluxo, valores,
                      ":x: Essa automação precisa de aprovação, mas não há canal de administradores configurado. "
                      "Avise o time de suporte.")
            return
        pedido.update(estado="admin", valores=valores, admin_canal=canal_adm)
        resp = client.chat_postMessage(
            channel=canal_adm, text=f"Pedido aguardando aprovação: {fluxo['titulo']}",
            blocks=blocos_admin(fluxo, pedido, valores, pid),
        )
        pedido["admin_ts"] = resp["ts"]
        rodape = ":hourglass_flowing_sand: Enviei seu pedido para aprovação de um administrador. Aviso aqui quando houver resposta."
        atualizar(
            client, pedido["canal"], pedido.get("msg_ts"),
            [_secao(cabecalho_fluxo(fluxo)), _secao(com_resumo(rodape, auto, valores))], rodape,
        )
        log.info("automacao fluxo=%s usuario=%s enviada para aprovação", fluxo["id"], pedido["solicitante"])

    def pedido_do_clique(body, client):
        """
        Busca o pedido do botão clicado e confere a permissão:
        na fase "usuario" só quem pediu; na fase "admin" só administradores.
        """
        pid = body["actions"][0]["value"]
        usuario = body["user"]["id"]
        canal = body["channel"]["id"]
        thread = body.get("message", {}).get("thread_ts")
        pedido = obter_pendente(pid)
        if pedido is None:
            avisar(client, canal, usuario, "Esse pedido expirou ou já foi tratado.", thread)
            return None, None, None
        if pedido["estado"] == "admin":
            if not eh_admin(usuario):
                avisar(client, canal, usuario, "Só administradores podem aprovar ou recusar este pedido.", thread)
                return None, None, None
        elif usuario != pedido["solicitante"]:
            avisar(client, canal, usuario, "Só quem fez a pergunta pode confirmar, editar ou cancelar esta automação.", thread)
            return None, None, None
        fluxo = fluxo_por_id(pedido["fluxo_id"])
        if automacao_do_fluxo(fluxo) is None:
            retirar_pendente(pid)
            avisar(client, canal, usuario, "Essa automação não está mais disponível.", thread)
            return None, None, None
        return pid, pedido, fluxo

    def texto_botao_formulario(pedido, fluxo):
        if pedido["estado"] == "admin":
            return "Aprovar e executar"
        if modo_da_automacao(automacao_do_fluxo(fluxo)) == "admin":
            return "Enviar p/ aprovação"
        return "Executar"

    def seguir(client, pid, pedido, fluxo, valores, quem):
        """Depois que os dados estão completos: executa ou manda para os admins, conforme o modo."""
        if pedido["estado"] == "usuario" and modo_da_automacao(automacao_do_fluxo(fluxo)) == "admin":
            enviar_para_admin(client, pid, pedido, fluxo, valores)
            return
        if retirar_pendente(pid) is None:  # clique duplo / outro admin já decidiu
            return
        aprovado_por = quem if pedido["estado"] == "admin" else None
        ok = executar(fluxo, valores, pedido, aprovado_por)
        finalizar(client, pedido, fluxo, valores, texto_resultado(ok),
                  decidido_por=aprovado_por, avisar_solicitante=bool(aprovado_por))

    # ---- mensagem no canal --------------------------------------------------
    @app.event("message")
    def tratar_mensagem(event, say, client):
        # Só o canal configurado (DMs e outros canais são descartados).
        if event.get("channel") != SLACK_CHANNEL_ID:
            log.info("ignorada: mensagem em outro canal (%s); o bot só atende %s", event.get("channel"), SLACK_CHANNEL_ID)
            return
        # Ignora bots (inclusive o próprio) e subtipos (edições, apagadas, entradas no canal...).
        if event.get("bot_id") or event.get("subtype"):
            return
        # Ignora respostas dentro de threads existentes.
        ts = event.get("ts")
        thread_ts = event.get("thread_ts")
        if thread_ts and thread_ts != ts:
            log.info("ignorada: resposta dentro de thread (o bot só atende mensagens novas)")
            return

        texto = event.get("text") or ""
        if not normalizar(texto):
            return

        resultado = classificar(texto)
        fluxo = fluxo_por_id(resultado["flow_id"])
        auto = automacao_do_fluxo(fluxo)
        modo = modo_da_automacao(auto)
        usuario = event.get("user", "")
        brutos = extrair_parametros(auto, texto) if auto else {}
        valores, erros = validar_parametros(auto, brutos) if auto else ({}, {})
        log.info(
            "canal=%s usuario=%s msg=%r fluxo=%s etapa=%s detalhe=%r nota=%.3f automacao=%s parametros=%s erros=%s",
            event.get("channel"), usuario, texto[:120],
            resultado["flow_id"] or "Nenhuma das opções", resultado["etapa"], resultado["detalhe"],
            resultado["nota"], modo if auto else "não", valores, erros,
        )

        try:
            # Fluxo sem automação: só responde, como antes.
            if auto is None:
                say(text=montar_resposta(resultado), thread_ts=ts)
                return

            pedido = {
                "fluxo_id": fluxo["id"], "texto": texto[:2000], "solicitante": usuario,
                "canal": event.get("channel"), "thread_ts": ts, "estado": "usuario",
                # Para o formulário: valor padronizado quando é válido, bruto quando não é.
                "valores": {n: (brutos.get(n) if n in erros else valores.get(n)) or "" for n in brutos},
            }

            # Modo automático com tudo certo: dispara direto, sem guardar pedido.
            if not erros and modo == "automatico":
                ok = executar(fluxo, valores, pedido)
                say(text=cabecalho_fluxo(fluxo) + "\n\n" + com_resumo(texto_resultado(ok), auto, valores), thread_ts=ts)
                return

            pid = criar_pendente(pedido)
            pedido = obter_pendente(pid)

            # Modo admin com tudo certo: avisa a pessoa e manda para os admins.
            if not erros and modo == "admin":
                resp = say(text=cabecalho_fluxo(fluxo), blocks=[_secao(cabecalho_fluxo(fluxo))], thread_ts=ts)
                pedido["msg_ts"] = resp["ts"]
                enviar_para_admin(client, pid, pedido, fluxo, valores)
                return

            # Faltam dados (qualquer modo) ou modo perguntar: botões para quem pediu.
            resp = say(
                text=cabecalho_fluxo(fluxo),  # texto de fallback (notificações)
                blocks=blocos_pedido(fluxo, valores if not erros else pedido["valores"], erros, pid),
                thread_ts=ts,
            )
            pedido["msg_ts"] = resp["ts"]
        except Exception:
            log.exception("Falha ao tratar mensagem no canal %s (ts=%s)", event.get("channel"), ts)

    # ---- botões --------------------------------------------------------------
    @app.action("auto_executar")
    def clicar_executar(ack, body, client):
        ack()
        try:
            pid, pedido, fluxo = pedido_do_clique(body, client)
            if pedido is None:
                return
            valores, erros = validar_parametros(automacao_do_fluxo(fluxo), pedido["valores"])
            if erros:  # a configuração mudou e agora falta algo: abre o formulário
                client.views_open(trigger_id=body["trigger_id"],
                                  view=montar_formulario(fluxo, pedido["valores"], pid, texto_botao_formulario(pedido, fluxo)))
                return
            seguir(client, pid, pedido, fluxo, valores, body["user"]["id"])
        except Exception:
            log.exception("Falha ao executar automação")

    @app.action("auto_editar")
    def clicar_editar(ack, body, client):
        ack()
        try:
            pid, pedido, fluxo = pedido_do_clique(body, client)
            if pedido is None:
                return
            client.views_open(trigger_id=body["trigger_id"],
                              view=montar_formulario(fluxo, pedido["valores"], pid, texto_botao_formulario(pedido, fluxo)))
        except Exception:
            log.exception("Falha ao abrir o formulário")

    @app.action("auto_cancelar")
    def clicar_cancelar(ack, body, client):
        ack()
        try:
            pid, pedido, fluxo = pedido_do_clique(body, client)
            if pedido is None or retirar_pendente(pid) is None:
                return
            finalizar(client, pedido, fluxo, pedido["valores"], "Automação cancelada.")
            log.info("automacao cancelada fluxo=%s usuario=%s", pedido["fluxo_id"], pedido["solicitante"])
        except Exception:
            log.exception("Falha ao cancelar automação")

    @app.action("auto_recusar")
    def clicar_recusar(ack, body, client):
        ack()
        try:
            pid, pedido, fluxo = pedido_do_clique(body, client)
            if pedido is None or pedido["estado"] != "admin" or retirar_pendente(pid) is None:
                return
            admin = body["user"]["id"]
            finalizar(client, pedido, fluxo, pedido["valores"], ":no_entry: Pedido recusado por um administrador.",
                      decidido_por=admin, avisar_solicitante=True)
            log.info("automacao recusada fluxo=%s usuario=%s admin=%s", pedido["fluxo_id"], pedido["solicitante"], admin)
        except Exception:
            log.exception("Falha ao recusar automação")

    # ---- formulário ---------------------------------------------------------
    @app.view("auto_formulario")
    def enviar_formulario(ack, body, view, client):
        pid = view.get("private_metadata", "")
        pedido = obter_pendente(pid)
        usuario = body["user"]["id"]
        if pedido is None:
            ack()
            return
        pode = eh_admin(usuario) if pedido["estado"] == "admin" else usuario == pedido["solicitante"]
        fluxo = fluxo_por_id(pedido["fluxo_id"])
        auto = automacao_do_fluxo(fluxo)
        if not pode or auto is None:
            ack()
            return

        digitados = ler_formulario(auto, view)
        valores, erros = validar_parametros(auto, digitados)
        if erros:
            # Mostra o erro embaixo de cada campo e mantém o formulário aberto.
            ack(response_action="errors", errors={"p_" + n: msg for n, msg in erros.items()})
            return
        ack()  # fecha o formulário na hora; o resto vem em seguida
        try:
            pedido["valores"] = valores
            seguir(client, pid, pedido, fluxo, valores, usuario)
        except Exception:
            log.exception("Falha ao continuar o pedido pelo formulário")

    log.info("Bot iniciado em Socket Mode; ouvindo apenas o canal %s", SLACK_CHANNEL_ID)
    SocketModeHandler(app, SLACK_APP_TOKEN).start()


# ---------------------------------------------------------------------------
# 8. Modos de teste e ponto de entrada
# ---------------------------------------------------------------------------
def imprimir_resultado(texto, resultado):
    fluxo = fluxo_por_id(resultado["flow_id"])
    auto = automacao_do_fluxo(fluxo)
    print(f"Mensagem : {texto}")
    print(f"Fluxo    : {resultado['flow_id'] or 'Nenhuma das opções'}")
    print(f"Etapa    : {resultado['etapa']}")
    print(f"Detalhe  : {resultado['detalhe']}")
    print(f"Nota     : {resultado['nota']:.3f}")
    print(f"Automação: {modo_da_automacao(auto) if auto else 'não'}")
    if auto:
        valores, erros = validar_parametros(auto, extrair_parametros(auto, texto))
        for p in parametros_da_automacao(auto):
            nome = p["nome"]
            situacao = f"ERRO: {erros[nome]}" if nome in erros else "ok"
            print(f"  {nome:<12} = {valores.get(nome) or '-':<20} ({situacao})")


# Casos que documentam o comportamento atual, inclusive o erro conhecido do caso IAC.
# None = "Nenhuma das opções"; "*" = qualquer fluxo, desde que decidido pela etapa de exemplos.
CASOS_AUTOTESTE = [
    ("meu gestor está de férias, como altero o aprovador?", "aprovador_ferias", "palavra_chave"),
    ("Preciso reprocessar o card SD-4410", "reprocessamento", "palavra_chave"),
    ("O IAC-2231 está travado e apareceu cancelado automaticamente no histórico",
     "cancelado_automaticamente", "palavra_chave"),
    ("card gbd parado em awaiting business approval", "fluxo_gbd", "palavra_chave"),
    ("abri um chamado de acesso e o líder não consegue ver nada pra aprovar", "*", "exemplo"),
    ("bom dia pessoal", None, "nenhuma"),
]


def autoteste():
    falhas = 0
    for i, (texto, fluxo_esperado, etapa_esperada) in enumerate(CASOS_AUTOTESTE, 1):
        r = classificar(texto)
        ok = r["etapa"] == etapa_esperada and (fluxo_esperado == "*" or r["flow_id"] == fluxo_esperado)
        falhas += not ok
        print(f"--- Caso {i}: {'OK' if ok else 'DIFERENTE DO ESPERADO'}")
        imprimir_resultado(texto, r)
        if not ok:
            esperado = "qualquer fluxo" if fluxo_esperado == "*" else (fluxo_esperado or "Nenhuma das opções")
            print(f"Esperado : {esperado} ({etapa_esperada})")
        print()
    print(f"{len(CASOS_AUTOTESTE) - falhas}/{len(CASOS_AUTOTESTE)} casos conforme o esperado.")
    return falhas == 0


if __name__ == "__main__":
    args = sys.argv[1:]
    try:
        if args and args[0] in ("--testar", "--disparar"):
            if len(args) < 2:
                sys.exit(f'Uso: python bot.py {args[0]} "texto da mensagem"')
            texto = " ".join(args[1:])
            resultado = classificar(texto)
            imprimir_resultado(texto, resultado)
            if args[0] == "--disparar":
                fluxo = fluxo_por_id(resultado["flow_id"])
                auto = automacao_do_fluxo(fluxo)
                if auto is None:
                    sys.exit("\nEsse fluxo não tem automação configurada (webhook_url vazio ou ausente).")
                valores, erros = validar_parametros(auto, extrair_parametros(auto, texto))
                if erros:
                    sys.exit("\nNão disparei: faltam ou estão incorretos os parâmetros: " + ", ".join(erros))
                ok, detalhe = disparar_automacao(fluxo, valores, texto, "terminal", "terminal")
                print(f"\nDisparo  : {'OK' if ok else 'FALHOU'} ({detalhe})")
                print("Confira o audit log da regra no Jira para ver se ela rodou.")
        elif args and args[0] == "--autoteste":
            sys.exit(0 if autoteste() else 1)
        else:
            iniciar_slack()
    except ValueError as e:
        sys.exit(f"Erro no fluxos.json: {e}")
