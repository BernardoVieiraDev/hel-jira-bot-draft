"""
Conversa com o Jira.

- disparar_automacao: chama o webhook ("Incoming webhook") da regra do Jira Automation,
  com o segredo no cabeçalho X-Automation-Webhook-Token e os parâmetros no corpo JSON.
  Atenção: o Jira responde 200 ao RECEBER o pedido, antes de a regra rodar; um 200 não
  garante que a regra deu certo (confira o audit log da regra).
- buscar_conta_jira: acha o accountId de uma pessoa pelo e-mail (para Reporter/Assignee).
  Precisa de JIRA_URL, JIRA_EMAIL e JIRA_API_TOKEN no .env; sem eles, devolve "".
"""
import base64
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from helpjira import config
from helpjira.parametros import automacao_do_fluxo, parametros_da_automacao

log = logging.getLogger(__name__)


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

    config.atualizar_env()  # garante que o .env mais recente foi lido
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
        with urllib.request.urlopen(req, timeout=config.TIMEOUT_WEBHOOK) as resp:
            return True, f"HTTP {resp.status}"
    except urllib.error.HTTPError as e:
        corpo_erro = e.read().decode("utf-8", "replace")[:300]
        return False, f"HTTP {e.code}: {corpo_erro}"
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return False, f"falha de conexão: {e}"


# Cache: e-mail -> (accountId, quando buscou).
_cache_contas_jira = {}  # email -> (accountId, quando)


def buscar_conta_jira(email):
    """Devolve o accountId do Jira para o e-mail, ou "" se não achar ou não estiver configurado."""
    email = (email or "").strip().lower()
    if not email:
        return ""
    config.atualizar_env()  # relê o .env se mudou
    url = os.environ.get("JIRA_URL", "").strip().rstrip("/")
    login = os.environ.get("JIRA_EMAIL", "").strip()
    token = os.environ.get("JIRA_API_TOKEN", "").strip()
    if not (url and login and token):
        return ""
    em_cache = _cache_contas_jira.get(email)
    if em_cache and time.time() - em_cache[1] < config.VALIDADE_CACHE_USUARIO:
        return em_cache[0]

    credencial = base64.b64encode(f"{login}:{token}".encode()).decode()
    req = urllib.request.Request(
        f"{url}/rest/api/3/user/search?query={urllib.parse.quote(email)}",
        headers={"Authorization": f"Basic {credencial}", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=config.TIMEOUT_WEBHOOK) as resp:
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
