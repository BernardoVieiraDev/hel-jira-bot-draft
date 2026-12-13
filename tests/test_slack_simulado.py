"""
Simulação do Slack e do Jira, sem rede: testa o caminho completo de uma mensagem
(classificar -> parâmetros -> modo -> botões/formulário -> webhook).

- A API do Slack é trocada por funções falsas que guardam cada chamada em `slack.chamadas`.
- O Jira é um servidor HTTP local que guarda cada webhook recebido em `jira.webhooks`.
- Usa um fluxos.json temporário, então não depende da configuração real.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

pytest.importorskip("slack_bolt")

from slack_bolt.request import BoltRequest  # noqa: E402
from slack_sdk import WebClient  # noqa: E402
from slack_sdk.web import SlackResponse  # noqa: E402

from helpjira import config, fluxos, jira as modulo_jira  # noqa: E402
from helpjira.classificacao import registro  # noqa: E402
from helpjira.llm import cliente as cliente_llm_modulo  # noqa: E402
from helpjira.llm.cliente import ClienteLLMFalso  # noqa: E402
from helpjira.slack import app as modulo_app  # noqa: E402

CANAL, CANAL_ADMIN, USUARIO, ADMIN, OUTRO = "C1", "CADM", "U1", "UADM", "U9"


# ---------------------------------------------------------------------------
# Jira falso
# ---------------------------------------------------------------------------
class JiraFalso:
    def __init__(self):
        self.webhooks = []      # (caminho, token, corpo)
        self.buscas = []        # caminhos de GET /rest/api/3/user/search
        dono = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers["Content-Length"])
                dono.webhooks.append((self.path, self.headers.get("X-Automation-Webhook-Token"),
                                      json.loads(self.rfile.read(n))))
                self.send_response(200)
                self.end_headers()

            def do_GET(self):
                dono.buscas.append(self.path)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps([{"accountId": "ACC-ANA", "emailAddress": "ana@empresa.com"}]).encode())

            def log_message(self, *a):
                pass

        self.servidor = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.servidor.server_port}"
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()


# ---------------------------------------------------------------------------
# Slack falso
# ---------------------------------------------------------------------------
class SlackFalso:
    def __init__(self, app):
        self.app = app
        self.chamadas = []  # (metodo, kwargs)

    def evento(self, texto, ts, usuario=USUARIO, canal=CANAL, thread_ts=None):
        ev = {"type": "message", "channel": canal, "user": usuario, "text": texto, "ts": ts}
        if thread_ts:
            ev["thread_ts"] = thread_ts
        self._enviar({"type": "event_callback", "team_id": "T1", "api_app_id": "A1", "event": ev})

    def clique(self, acao, pid, usuario, canal=CANAL):
        self._enviar({
            "type": "block_actions", "team": {"id": "T1"}, "user": {"id": usuario}, "api_app_id": "A1",
            "trigger_id": "trg", "channel": {"id": canal}, "message": {"ts": "x"},
            "container": {"type": "message"},
            "actions": [{"action_id": acao, "value": pid, "type": "button", "block_id": "b"}],
        })

    def formulario(self, pid, usuario, valores):
        estado = {"p_" + k: {"v": {"type": "plain_text_input", "value": v}} for k, v in valores.items()}
        return self._enviar({
            "type": "view_submission", "team": {"id": "T1"}, "user": {"id": usuario}, "api_app_id": "A1",
            "view": {"id": "V", "type": "modal", "callback_id": "auto_formulario",
                     "private_metadata": pid, "state": {"values": estado}},
        })

    def _enviar(self, corpo):
        return self.app.dispatch(BoltRequest(body=corpo, mode="socket_mode"))

    # ---- consultas ----
    def de(self, metodo, canal=None):
        return [kw for m, kw in self.chamadas if m == metodo and (canal is None or kw.get("channel") == canal)]

    def textos(self, metodo, canal=None):
        return [kw.get("text", "") for kw in self.de(metodo, canal)]

    def botoes(self, kw):
        return [e for b in (kw.get("blocks") or []) if b["type"] == "actions" for e in b["elements"]]

    def ultimo_pid(self, canal):
        for m, kw in reversed(self.chamadas):
            if kw.get("channel") == canal and self.botoes(kw):
                return self.botoes(kw)[0]["value"]
        raise AssertionError(f"nenhuma mensagem com botões no canal {canal}")


def _montar(tmp_path, monkeypatch, jira, lista, nome_arquivo="fluxos.json", classificador="atual",
            parametros=None, cliente_llm=None):
    """Sobe o bot com Slack e Jira falsos, um arquivo de fluxos temporário e a estratégia pedida."""
    arq = tmp_path / nome_arquivo
    arq.write_text(json.dumps(lista), encoding="utf-8")
    arq_params = tmp_path / "classificacao.json"
    arq_params.write_text(json.dumps({nome_arquivo: parametros or {}}), encoding="utf-8")

    monkeypatch.setattr(config, "ARQUIVO_FLUXOS", str(arq))
    monkeypatch.setattr(config, "ARQUIVO_CLASSIFICACAO", str(arq_params))
    monkeypatch.setattr(config, "CLASSIFICADOR", classificador)
    monkeypatch.setattr(config, "ARQUIVO_ENV", str(tmp_path / ".env-que-nao-existe"))
    monkeypatch.setattr(config, "SLACK_BOT_TOKEN", "xoxb-teste")
    monkeypatch.setattr(config, "SLACK_APP_TOKEN", "xapp-teste")
    monkeypatch.setattr(config, "SLACK_CHANNEL_ID", CANAL)
    for f in lista:
        if f.get("automacao"):
            monkeypatch.setenv(f["automacao"]["token_env"], f"segredo-{f['id']}")
    monkeypatch.setenv("SLACK_ADMIN_CHANNEL_ID", CANAL_ADMIN)
    monkeypatch.setenv("SLACK_ADMIN_IDS", ADMIN)
    monkeypatch.setenv("JIRA_URL", jira.url)
    monkeypatch.setenv("JIRA_EMAIL", "bot@empresa.com")
    monkeypatch.setenv("JIRA_API_TOKEN", "tk")
    monkeypatch.setenv("LLM_ATIVO", "0")
    fluxos.limpar_cache()
    registro.limpar_cache()
    cliente_llm_modulo.definir_cliente(cliente_llm)
    modulo_jira._cache_contas_jira.clear()

    capturado = {}

    def resposta(cliente, dados):
        return SlackResponse(client=cliente, http_verb="POST", api_url="x", req_args={},
                             data=dados, headers={}, status_code=200)

    monkeypatch.setattr(WebClient, "auth_test",
                        lambda self, **kw: resposta(self, {"ok": True, "user_id": "UB", "bot_id": "BB", "team_id": "T1"}))
    monkeypatch.setattr(WebClient, "users_info",
                        lambda self, **kw: resposta(self, {"ok": True, "user": {"real_name": "Ana", "profile": {"email": "ana@empresa.com"}}}))
    for metodo in ("chat_postMessage", "chat_update", "chat_postEphemeral", "views_open"):
        def falso(self, _m=metodo, **kw):
            capturado["slack"].chamadas.append((_m, kw))
            return resposta(self, {"ok": True, "ts": f"9.{len(capturado['slack'].chamadas)}"})
        monkeypatch.setattr(WebClient, metodo, falso)

    class HandlerFalso:
        def __init__(self, app, token):
            capturado["app"] = app

        def start(self):
            pass

    App = modulo_app.App
    monkeypatch.setattr(modulo_app, "SocketModeHandler", HandlerFalso)
    # process_before_response=True: os handlers rodam na hora, sem threads (teste determinístico).
    monkeypatch.setattr(modulo_app, "App", lambda token: App(
        token=token, token_verification_enabled=False, process_before_response=True))
    capturado["slack"] = SlackFalso(None)
    modulo_app.iniciar_slack()
    capturado["slack"].app = capturado["app"]
    return capturado["slack"]


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    jira = JiraFalso()
    automacoes = [
        ("auto", "automatico", ["reprocessar"], [{"nome": "card", "tipo": "card"}]),
        ("pergunta", "perguntar", ["iac travado"], [{"nome": "card", "tipo": "card", "projetos": ["IAC"]}]),
        ("adm", "admin", ["gestor esta de ferias"], [
            {"nome": "card", "tipo": "card", "projetos": ["SD"]},
            {"nome": "matricula", "tipo": "numero", "regex": r"matr[ií]cula\D{0,3}(\d+)"},
        ]),
    ]
    lista = [{
        "id": fid, "titulo": f"Fluxo {fid}", "palavras": palavras, "exemplos": [], "resposta": f"Resposta {fid}",
        "automacao": {"webhook_url": f"{jira.url}/{fid}", "token_env": f"TOKEN_TESTE_{fid.upper()}",
                      "modo": modo, "parametros": params},
    } for fid, modo, palavras, params in automacoes]
    slack = _montar(tmp_path, monkeypatch, jira, lista)
    yield slack, jira
    fluxos.limpar_cache()
    registro.limpar_cache()


def test_modo_automatico_dispara_sem_perguntar(ambiente):
    slack, jira = ambiente
    slack.evento("preciso reprocessar o SD-1", "1.1")
    assert len(jira.webhooks) == 1
    caminho, token, corpo = jira.webhooks[0]
    assert (caminho, token) == ("/auto", "segredo-auto")
    assert corpo["card"] == "SD-1" and corpo["issues"] == ["SD-1"]
    assert corpo["usuario_email"] == "ana@empresa.com" and corpo["usuario_jira"] == "ACC-ANA"
    assert "Pedido enviado ao Jira" in slack.textos("chat_postMessage", CANAL)[-1]


def test_modo_perguntar_so_quem_pediu_confirma_e_sem_disparo_duplo(ambiente):
    slack, jira = ambiente
    slack.evento("meu iac travado IAC-5", "2.1")
    msg = slack.de("chat_postMessage", CANAL)[-1]
    assert [b["text"]["text"] for b in slack.botoes(msg)] == ["Sim, executar", "Editar dados", "Cancelar"]
    pid = slack.ultimo_pid(CANAL)
    slack.clique("auto_executar", pid, OUTRO)
    assert "Só quem fez a pergunta" in slack.textos("chat_postEphemeral")[-1]
    slack.clique("auto_executar", pid, USUARIO)
    slack.clique("auto_executar", pid, USUARIO)
    assert [w[2]["card"] for w in jira.webhooks] == ["IAC-5"]


def test_modo_admin_aprovado(ambiente):
    slack, jira = ambiente
    slack.evento("meu gestor está de férias, troca o aprovador do SD-7 para matrícula 123", "3.1")
    assert not jira.webhooks
    assert "aprovação" in slack.textos("chat_update", CANAL)[-1]
    pid = slack.ultimo_pid(CANAL_ADMIN)
    slack.clique("auto_executar", pid, USUARIO, CANAL_ADMIN)
    assert "Só administradores" in slack.textos("chat_postEphemeral")[-1]
    assert not jira.webhooks
    slack.clique("auto_executar", pid, ADMIN, CANAL_ADMIN)
    assert len(jira.webhooks) == 1
    corpo = jira.webhooks[0][2]
    assert (corpo["card"], corpo["matricula"], corpo["aprovado_por"]) == ("SD-7", "123", ADMIN)
    assert any(t.startswith(f"<@{USUARIO}>") for t in slack.textos("chat_postMessage", CANAL))


def test_modo_admin_com_dados_faltando_formulario_e_recusa(ambiente):
    slack, jira = ambiente
    slack.evento("meu gestor está de férias, troca o aprovador do IAC-1", "4.1")
    msg = slack.de("chat_postMessage", CANAL)[-1]
    assert [b["text"]["text"] for b in slack.botoes(msg)] == ["Preencher dados", "Cancelar"]
    pid = slack.ultimo_pid(CANAL)
    slack.clique("auto_editar", pid, USUARIO)
    assert slack.de("views_open")[-1]["view"]["submit"]["text"] == "Enviar p/ aprovação"
    resp = slack.formulario(pid, USUARIO, {"card": "IAC-1", "matricula": "abc"})
    erros = json.loads(resp.body)["errors"]
    assert erros == {"p_card": "O card precisa ser do projeto SD.", "p_matricula": "Digite só números."}
    slack.formulario(pid, USUARIO, {"card": "sd-9", "matricula": "55"})
    pid_admin = slack.ultimo_pid(CANAL_ADMIN)
    slack.clique("auto_recusar", pid_admin, ADMIN, CANAL_ADMIN)
    assert not jira.webhooks
    assert "recusado" in slack.textos("chat_update", CANAL)[-1]


def test_admin_sem_canal_configurado_avisa(ambiente, monkeypatch):
    slack, jira = ambiente
    monkeypatch.delenv("SLACK_ADMIN_CHANNEL_ID")
    slack.evento("meu gestor está de férias, troca o aprovador do SD-8 matricula 1", "5.1")
    assert not jira.webhooks
    assert "não há canal de administradores" in slack.textos("chat_update", CANAL)[-1]


def test_mensagens_ignoradas(ambiente):
    slack, jira = ambiente
    slack.evento("preciso reprocessar o SD-1", "6.2", canal="COUTRO")
    slack.evento("preciso reprocessar o SD-1", "6.3", thread_ts="6.1")
    assert not jira.webhooks and not slack.chamadas


def test_erro_do_jira_nao_aparece_no_canal(ambiente, monkeypatch):
    slack, jira = ambiente
    monkeypatch.delenv("TOKEN_TESTE_AUTO")
    slack.evento("preciso reprocessar o SD-1", "7.1")
    texto = slack.textos("chat_postMessage", CANAL)[-1]
    assert "Não consegui acionar" in texto and "TOKEN_TESTE_AUTO" not in texto


# ---------------------------------------------------------------------------
# Fase 8: híbrido + fluxos_itsm.json + LLM falso
# ---------------------------------------------------------------------------
ITSM = json.loads(open(config.caminho_do_projeto("config/fluxos_itsm.json"), encoding="utf-8").read())


@pytest.fixture
def itsm(tmp_path, monkeypatch):
    """Função que sobe o bot com o híbrido, uma cópia do fluxos_itsm.json e limiares dados."""
    pytest.importorskip("sklearn")
    jira = JiraFalso()
    lista = json.loads(json.dumps(ITSM))
    for f in lista:  # automações apontando para o Jira falso
        if f.get("automacao", {}).get("webhook_url"):
            f["automacao"]["webhook_url"] = f"{jira.url}/{f['id']}"

    def subir(tau_alto, tau_baixo, cliente=None):
        params = {"hibrido": {"tau_alto": tau_alto, "tau_baixo": tau_baixo, "usar_llm": True}}
        return _montar(tmp_path, monkeypatch, jira, lista, "fluxos_itsm.json", "hibrido", params, cliente), jira

    yield subir
    cliente_llm_modulo.definir_cliente(None)
    fluxos.limpar_cache()
    registro.limpar_cache()


def _llm_programado(extracao=None, desempate=None, dois=None, resumo=None):
    """Cliente falso que responde conforme o tipo de pedido (pelo schema)."""
    def responder(sistema, usuario, schema):
        props = schema["properties"]
        if "dois_pedidos" in props:
            return dois or {"dois_pedidos": False, "trecho_a": "", "trecho_b": ""}
        if "resumo" in props:
            return resumo or TimeoutError("sem resumo")
        if "flow_id" in props:
            opcoes = props["flow_id"]["enum"]
            return desempate(opcoes) if desempate else {"flow_id": opcoes[0], "segundo_assunto": "nenhum"}
        return extracao or {n: None for n in props}
    return ClienteLLMFalso(responder)


def _botoes_sugestao(slack):
    msg = [kw for kw in slack.de("chat_postMessage", CANAL) if any(
        b["action_id"].startswith("sugestao") for b in slack.botoes(kw))][-1]
    return slack.botoes(msg)


def test_hibrido_voce_quis_dizer_e_escolha(itsm):
    slack, jira = itsm(tau_alto=1.01, tau_baixo=1.01)  # tudo cai na zona baixa
    slack.evento("preciso que o SD-12 seja reprocessado, deu erro de integração", "10.1")
    botoes = _botoes_sugestao(slack)
    assert len(botoes) == 4 and botoes[-1]["text"]["text"] == "Nenhum desses"
    assert "Você quis dizer" in slack.textos("chat_postMessage", CANAL)[-1]
    escolha = [b for b in botoes if b["value"].endswith("|reprocessamento")][0]
    slack.clique(escolha["action_id"], escolha["value"], OUTRO)
    assert "Só quem escreveu" in slack.textos("chat_postEphemeral")[-1]
    slack.clique(escolha["action_id"], escolha["value"], USUARIO)
    assert not jira.webhooks  # reprocessamento é "perguntar": ainda falta confirmar
    pid = slack.ultimo_pid(CANAL)
    slack.clique("auto_executar", pid, USUARIO)
    assert [w[2]["card"] for w in jira.webhooks] == ["SD-12"]
    slack.clique(escolha["action_id"], escolha["value"], USUARIO)  # clique repetido: nada acontece
    assert len(jira.webhooks) == 1


def test_hibrido_nenhum_desses(itsm):
    slack, jira = itsm(tau_alto=1.01, tau_baixo=1.01)
    slack.evento("alguém sabe onde fica a sala Amazonas?", "11.1")
    nenhum = _botoes_sugestao(slack)[-1]
    slack.clique(nenhum["action_id"], nenhum["value"], USUARIO)
    assert "Pode detalhar" in slack.textos("chat_update", CANAL)[-1]
    assert not jira.webhooks


def test_u2_llm_preenche_mas_nunca_dispara_sozinho(itsm):
    # virar_reporter é "automatico"; o card veio do LLM -> vira pergunta para quem pediu.
    llm = _llm_programado(extracao={"card": "SD-4010"},
                          desempate=lambda opcoes: {"flow_id": "virar_reporter" if "virar_reporter" in opcoes
                                                    else opcoes[0], "segundo_assunto": "nenhum"})
    slack, jira = itsm(tau_alto=0.0, tau_baixo=0.0, cliente=llm)
    slack.evento("quero ser o reporter desse card, é o sd quatro mil e dez", "12.1")
    assert not jira.webhooks
    msg = slack.de("chat_postMessage", CANAL)[-1]
    assert [b["text"]["text"] for b in slack.botoes(msg)] == ["Sim, executar", "Editar dados", "Cancelar"]
    assert "SD-4010" in json.dumps(msg["blocks"], ensure_ascii=False)
    assert "confira" in json.dumps(msg["blocks"], ensure_ascii=False)
    slack.clique("auto_executar", slack.ultimo_pid(CANAL), USUARIO)
    assert [w[2]["card"] for w in jira.webhooks] == ["SD-4010"]


def test_llm_com_timeout_o_bot_continua(itsm):
    slack, jira = itsm(tau_alto=1.01, tau_baixo=0.0, cliente=ClienteLLMFalso([TimeoutError("timeout")]))
    slack.evento("preciso que o SD-12 seja reprocessado, deu erro de integração", "13.1")
    assert "Você quis dizer" in slack.textos("chat_postMessage", CANAL)[-1]  # zona cinzenta -> baixa
    assert not jira.webhooks


def test_u3_dois_pedidos(itsm):
    llm = _llm_programado(desempate=lambda opcoes: {"flow_id": opcoes[0], "segundo_assunto": opcoes[1]},
                          dois={"dois_pedidos": True, "trecho_a": "primeiro", "trecho_b": "segundo"})
    slack, jira = itsm(tau_alto=1.01, tau_baixo=0.0, cliente=llm)
    slack.evento("reabre o SD-55 e já sobe a prioridade pra P1", "14.1")
    assert "Encontrei dois pedidos" in slack.textos("chat_postMessage", CANAL)[-1]
    botoes = _botoes_sugestao(slack)
    assert len(botoes) == 2  # sem "Nenhum desses"
    slack.clique(botoes[0]["action_id"], botoes[0]["value"], USUARIO)
    assert "Você escolheu" in slack.textos("chat_update", CANAL)[-1]


def test_u4_resumo_no_canal_de_admin(itsm):
    llm = _llm_programado(desempate=lambda opcoes: {"flow_id": "concluir_card" if "concluir_card" in opcoes
                                                    else opcoes[0], "segundo_assunto": "nenhum"},
                          resumo={"resumo": "Pede para fechar o card já resolvido", "pedido": "concluir o SD-77"})
    slack, jira = itsm(tau_alto=1.01, tau_baixo=0.0, cliente=llm)
    longo = ("Bom dia! O acesso que eu tinha pedido no SD-77 já está funcionando desde ontem, testei em dois "
             "sistemas e está tudo certo, então pode fechar o card para não ficar aberto na fila contando prazo à "
             "toa. Obrigado pela ajuda de todo o time, foi bem rápido desta vez e a equipe foi muito atenciosa com a gente.")
    assert len(longo) > 300
    slack.evento(longo, "15.1")
    assert not slack.de("chat_postMessage", CANAL_ADMIN)  # assunto veio do LLM: quem pediu confirma antes
    slack.clique("auto_executar", slack.ultimo_pid(CANAL), USUARIO)
    admin = slack.de("chat_postMessage", CANAL_ADMIN)
    assert admin and "Resumo (assistente)" in json.dumps(admin[-1]["blocks"], ensure_ascii=False)
    assert not jira.webhooks  # modo admin: espera a aprovação


def test_padrao_atual_nao_mostra_voce_quis_dizer(ambiente):
    slack, jira = ambiente
    slack.evento("bom dia pessoal", "16.1")
    assert slack.textos("chat_postMessage", CANAL)[-1] == config.RESPOSTA_PADRAO
    assert not any(slack.botoes(kw) for kw in slack.de("chat_postMessage", CANAL))


def test_u1_assunto_escolhido_pelo_llm_nunca_dispara_sozinho(itsm):
    # Zona cinzenta -> o LLM escolhe virar_reporter (modo "automatico") e o card está na mensagem.
    # Mesmo assim, quem pediu precisa confirmar antes do disparo.
    llm = _llm_programado(desempate=lambda opcoes: {"flow_id": "virar_reporter" if "virar_reporter" in opcoes
                                                    else opcoes[0], "segundo_assunto": "nenhum"})
    slack, jira = itsm(tau_alto=1.01, tau_baixo=0.0, cliente=llm)
    slack.evento("quero ser o reporter do SD-4010", "17.1")
    assert not jira.webhooks
    msg = slack.de("chat_postMessage", CANAL)[-1]
    assert [b["text"]["text"] for b in slack.botoes(msg)] == ["Sim, executar", "Editar dados", "Cancelar"]
    assert "O assistente identificou este assunto" in json.dumps(msg["blocks"], ensure_ascii=False)
    slack.clique("auto_executar", slack.ultimo_pid(CANAL), USUARIO)
    assert [w[2]["card"] for w in jira.webhooks] == ["SD-4010"]


def test_u1_assunto_do_llm_em_modo_admin_passa_por_quem_pediu(itsm):
    llm = _llm_programado(desempate=lambda opcoes: {"flow_id": "concluir_card" if "concluir_card" in opcoes
                                                    else opcoes[0], "segundo_assunto": "nenhum"})
    slack, jira = itsm(tau_alto=1.01, tau_baixo=0.0, cliente=llm)
    slack.evento("pode fechar o SD-77? já resolveu", "18.1")
    assert not slack.de("chat_postMessage", CANAL_ADMIN)  # ainda não foi para os admins
    slack.clique("auto_executar", slack.ultimo_pid(CANAL), USUARIO)
    assert slack.de("chat_postMessage", CANAL_ADMIN) and not jira.webhooks  # agora sim, e o admin aprova
