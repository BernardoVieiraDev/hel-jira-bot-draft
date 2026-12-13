"""
Integração com o Slack (slack_bolt em Socket Mode): recebe mensagens e cliques e decide o
que fazer. É a única parte que fala com a API do Slack.

Caminho de uma mensagem (tratar_mensagem):
  canal certo? -> obter_classificador().classificar() ->
    dois pedidos confirmados (U3, só com LLM)? -> botões "qual trato primeiro?";
    "Nenhuma das opções" com candidatos (estratégias novas) -> botões "Você quis dizer…?";
    senão processar_fluxo(): fluxo tem automação? -> extrair/validar parâmetros (U2: o LLM
    preenche obrigatórios faltantes, só como sugestão) -> conforme o modo: executa direto |
    pergunta (botões) | manda para o canal de admins (U4: resumo para mensagens longas).
Com CLASSIFICADOR=atual o comportamento é o de antes (sem "Você quis dizer").
Botões: auto_executar, auto_editar, auto_cancelar, auto_recusar, sugestao_escolher_N,
sugestao_nenhum. Formulário: auto_formulario.
Estado "usuario" = esperando quem pediu; "admin" = esperando um administrador;
"sugestao" = esperando quem pediu escolher o assunto.
"""
import logging
import os
import re
import sys
import time

from helpjira import config
from helpjira.classificacao import obter_classificador
from helpjira.config import RESPOSTA_PADRAO
from helpjira.fluxos import fluxo_por_id, obter_fluxos
from helpjira.llm.cliente import obter_cliente
from helpjira.llm.dois_pedidos import confirmar_dois_pedidos
from helpjira.llm.extracao import extrair_faltantes
from helpjira.llm.resumo import resumir
from helpjira.jira import buscar_conta_jira, disparar_automacao
from helpjira.parametros import (
    automacao_do_fluxo,
    extrair_parametros,
    modo_da_automacao,
    validar_parametros,
)
from helpjira.pedidos import criar_pendente, obter_pendente, retirar_pendente
from helpjira.slack.mensagens import (
    _secao,
    blocos_admin,
    blocos_pedido,
    blocos_sugestoes,
    cabecalho_fluxo,
    com_resumo,
    eh_admin,
    ler_formulario,
    montar_formulario,
    montar_resposta,
    texto_resultado,
)
from helpjira.texto import normalizar

try:
    from slack_bolt import App
    from slack_bolt.adapter.socket_mode import SocketModeHandler
except ImportError:  # permite usar --testar/--autoteste sem o slack_bolt instalado
    App = None
    SocketModeHandler = None

log = logging.getLogger(__name__)


def iniciar_slack():
    """Sobe o bot em Socket Mode, ouvindo só o canal config.SLACK_CHANNEL_ID."""
    faltando = [
        nome
        for nome, valor in (
            ("config.SLACK_BOT_TOKEN", config.SLACK_BOT_TOKEN),
            ("config.SLACK_APP_TOKEN", config.SLACK_APP_TOKEN),
            ("config.SLACK_CHANNEL_ID", config.SLACK_CHANNEL_ID),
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
    try:
        obter_classificador()  # treina já na subida (e falha cedo se o nome for inválido)
    except ValueError as e:
        sys.exit(f"Erro no classificador: {e}")
    log.info("fluxos=%s (%d fluxos) classificador=%s",
             os.path.basename(config.ARQUIVO_FLUXOS), len(fluxos), config.CLASSIFICADOR)
    if any(modo_da_automacao(automacao_do_fluxo(f)) == "admin" for f in fluxos if automacao_do_fluxo(f)) \
            and not config.canal_admin():
        log.warning("Há automações com modo 'admin', mas SLACK_ADMIN_CHANNEL_ID não está definido no .env")

    app = App(token=config.SLACK_BOT_TOKEN)
    cache_usuarios = {}  # ID do Slack -> (dados, quando)
    avisou_escopo = []

    def dados_do_usuario(uid):
        """E-mail e nome do Slack + accountId do Jira de quem pediu (com cache de 1 hora)."""
        em_cache = cache_usuarios.get(uid)
        if em_cache and time.time() - em_cache[1] < config.VALIDADE_CACHE_USUARIO:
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
        canal_adm = config.canal_admin()
        if not canal_adm:
            retirar_pendente(pid)
            log.error("automacao fluxo=%s precisa de aprovação, mas SLACK_ADMIN_CHANNEL_ID não está definido", fluxo["id"])
            finalizar(client, pedido, fluxo, valores,
                      ":x: Essa automação precisa de aprovação, mas não há canal de administradores configurado. "
                      "Avise o time de suporte.")
            return
        pedido.update(estado="admin", valores=valores, admin_canal=canal_adm)
        resumo = resumir(obter_cliente(), pedido["texto"])  # U4: só com LLM e mensagem longa
        resp = client.chat_postMessage(
            channel=canal_adm, text=f"Pedido aguardando aprovação: {fluxo['titulo']}",
            blocks=blocos_admin(fluxo, pedido, valores, pid, resumo),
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
        if pedido is None or pedido["estado"] == "sugestao":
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
    def processar_fluxo(client, fluxo, texto, usuario, canal, ts, assunto_do_llm=False):
        """
        Depois de saber o fluxo: responde, extrai parâmetros e segue conforme o modo.
        É o caminho de antes da classificação por estratégias, mais o U2 (LLM).
        assunto_do_llm=True: o fluxo foi escolhido pelo LLM (U1, desempate). Então a automação
        NUNCA roda direto nem vai direto ao admin: quem pediu confirma antes (como no U2).
        """
        auto = automacao_do_fluxo(fluxo)
        modo = modo_da_automacao(auto)

        # Fluxo sem automação: só responde, como antes.
        if auto is None:
            client.chat_postMessage(channel=canal, text=cabecalho_fluxo(fluxo), thread_ts=ts)
            return

        brutos = extrair_parametros(auto, texto)
        # U2: obrigatórios que a extração não achou -> o LLM tenta (só pré-preenche).
        sugeridos = extrair_faltantes(obter_cliente(), texto, auto, brutos)
        if sugeridos:
            brutos = {**brutos, **sugeridos}
            log.info("llm extracao fluxo=%s preencheu=%s (vai para confirmação)", fluxo["id"], sorted(sugeridos))
        valores, erros = validar_parametros(auto, brutos)

        pedido = {
            "fluxo_id": fluxo["id"], "texto": texto[:2000], "solicitante": usuario,
            "canal": canal, "thread_ts": ts, "estado": "usuario",
            # Para o formulário: valor padronizado quando é válido, bruto quando não é.
            "valores": {n: (brutos.get(n) if n in erros else valores.get(n)) or "" for n in brutos},
        }

        # Algo veio do LLM (assunto ou parâmetro)? Então quem pediu confirma antes de tudo.
        precisa_confirmar = bool(sugeridos) or assunto_do_llm
        if assunto_do_llm and modo != "perguntar":
            log.info("llm desempate fluxo=%s modo=%s rebaixado para perguntar neste pedido", fluxo["id"], modo)

        # Modo automático com tudo certo: dispara direto, sem guardar pedido.
        # Se algo veio do LLM, NUNCA dispara direto: vira "perguntar" neste pedido.
        if not erros and modo == "automatico" and not precisa_confirmar:
            ok = executar(fluxo, valores, pedido)
            client.chat_postMessage(channel=canal, thread_ts=ts,
                                    text=cabecalho_fluxo(fluxo) + "\n\n" + com_resumo(texto_resultado(ok), auto, valores))
            return

        pid = criar_pendente(pedido)
        pedido = obter_pendente(pid)

        # Modo admin com tudo certo: avisa a pessoa e manda para os admins
        # (com valor sugerido pelo LLM, a pessoa confirma antes).
        if not erros and modo == "admin" and not precisa_confirmar:
            resp = client.chat_postMessage(channel=canal, text=cabecalho_fluxo(fluxo),
                                           blocks=[_secao(cabecalho_fluxo(fluxo))], thread_ts=ts)
            pedido["msg_ts"] = resp["ts"]
            enviar_para_admin(client, pid, pedido, fluxo, valores)
            return

        # Faltam dados (qualquer modo), modo perguntar ou valor sugerido: botões para quem pediu.
        resp = client.chat_postMessage(
            channel=canal, thread_ts=ts,
            text=cabecalho_fluxo(fluxo),  # texto de fallback (notificações)
            blocks=blocos_pedido(fluxo, valores if not erros else pedido["valores"], erros, pid,
                                 sugeridos=set(sugeridos) - set(erros), assunto_do_llm=assunto_do_llm),
        )
        pedido["msg_ts"] = resp["ts"]

    def oferecer_opcoes(client, texto_intro, opcoes, texto, usuario, canal, ts, nenhum=True):
        """Botões de escolha de assunto (só quem escreveu pode clicar)."""
        pid = criar_pendente({"estado": "sugestao", "texto": texto[:2000], "solicitante": usuario,
                              "canal": canal, "thread_ts": ts, "opcoes": [fid for fid, _ in opcoes]})
        client.chat_postMessage(channel=canal, thread_ts=ts, text=texto_intro,
                                blocks=blocos_sugestoes(texto_intro, opcoes, pid, nenhum))

    @app.event("message")
    def tratar_mensagem(event, say, client):
        # Só o canal configurado (DMs e outros canais são descartados).
        if event.get("channel") != config.SLACK_CHANNEL_ID:
            log.info("ignorada: mensagem em outro canal (%s); o bot só atende %s", event.get("channel"), config.SLACK_CHANNEL_ID)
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

        canal = event.get("channel")
        usuario = event.get("user", "")
        resultado = obter_classificador().classificar(texto)
        fluxo = fluxo_por_id(resultado.flow_id)
        auto = automacao_do_fluxo(fluxo)
        modo = modo_da_automacao(auto)
        brutos = extrair_parametros(auto, texto) if auto else {}
        valores, erros = validar_parametros(auto, brutos) if auto else ({}, {})
        log.info(
            "canal=%s usuario=%s msg=%r fluxo=%s etapa=%s detalhe=%r nota=%.3f automacao=%s parametros=%s erros=%s "
            "metodo=%s confianca=%.3f candidatos=%s usou_llm=%s ms=%.1f zona=%s",
            canal, usuario, texto[:120],
            resultado.flow_id or "Nenhuma das opções", resultado.etapa, resultado.detalhe,
            resultado.confianca, modo if auto else "não", valores, erros,
            resultado.metodo, resultado.confianca,
            [(c, round(n, 3)) for c, n in resultado.candidatos[:3]], resultado.usou_llm, resultado.ms,
            resultado.zona or "-",
        )

        try:
            # U3: dois assuntos fortes -> o LLM confirma -> a pessoa escolhe qual tratar primeiro.
            if fluxo and resultado.segundo:
                outro = fluxo_por_id(resultado.segundo)
                trechos = confirmar_dois_pedidos(obter_cliente(), texto, fluxo, outro)
                if trechos:
                    intro = (f"Encontrei dois pedidos: *{fluxo['titulo']}* (“{trechos['trecho_a']}”) e "
                             f"*{outro['titulo']}* (“{trechos['trecho_b']}”). Qual trato primeiro? "
                             "Depois, mande o outro numa nova mensagem.")
                    oferecer_opcoes(client, intro, [(fluxo["id"], fluxo["titulo"]), (outro["id"], outro["titulo"])],
                                    texto, usuario, canal, ts, nenhum=False)
                    return

            if fluxo is None:
                # Estratégias novas: "Você quis dizer…?" com o top-3. O "atual" responde como antes.
                opcoes = [(c, fluxo_por_id(c)["titulo"]) for c, _ in resultado.candidatos[:3] if fluxo_por_id(c)]
                if resultado.metodo != "atual" and opcoes:
                    oferecer_opcoes(client, RESPOSTA_PADRAO + "\n*Você quis dizer…?*", opcoes, texto, usuario, canal, ts)
                    return
                say(text=montar_resposta(resultado.como_dict()), thread_ts=ts)
                return

            processar_fluxo(client, fluxo, texto, usuario, canal, ts, assunto_do_llm=resultado.etapa == "llm")
        except Exception:
            log.exception("Falha ao tratar mensagem no canal %s (ts=%s)", canal, ts)

    # ---- escolha de assunto ("Você quis dizer…?" e dois pedidos) -------------
    def _sugestao_do_clique(body, client):
        valor = body["actions"][0]["value"]
        pid = valor.split("|", 1)[0]
        usuario = body["user"]["id"]
        canal = body["channel"]["id"]
        thread = body.get("message", {}).get("thread_ts")
        pedido = obter_pendente(pid)
        if pedido is None or pedido.get("estado") != "sugestao":
            avisar(client, canal, usuario, "Essa pergunta expirou ou já foi respondida.", thread)
            return None, None
        if usuario != pedido["solicitante"]:
            avisar(client, canal, usuario, "Só quem escreveu a mensagem pode escolher o assunto.", thread)
            return None, None
        if retirar_pendente(pid) is None:  # clique duplo
            return None, None
        return pedido, valor

    def _ts_da_mensagem(body):
        return body.get("container", {}).get("message_ts") or body.get("message", {}).get("ts")

    @app.action(re.compile(r"^sugestao_escolher_\d+$"))
    def clicar_sugestao(ack, body, client):
        ack()
        try:
            pedido, valor = _sugestao_do_clique(body, client)
            if pedido is None:
                return
            fid = valor.split("|", 1)[1]
            fluxo = fluxo_por_id(fid)
            if fluxo is None or fid not in pedido["opcoes"]:
                avisar(client, pedido["canal"], pedido["solicitante"], "Esse assunto não está mais disponível.",
                       pedido["thread_ts"])
                return
            escolha = f"Você escolheu: *{fluxo['titulo']}*"
            atualizar(client, pedido["canal"], _ts_da_mensagem(body), [_secao(escolha)], escolha)
            log.info("sugestao escolhida fluxo=%s usuario=%s", fid, pedido["solicitante"])
            processar_fluxo(client, fluxo, pedido["texto"], pedido["solicitante"], pedido["canal"], pedido["thread_ts"])
        except Exception:
            log.exception("Falha ao tratar a escolha de assunto")

    @app.action("sugestao_nenhum")
    def clicar_nenhum(ack, body, client):
        ack()
        try:
            pedido, _ = _sugestao_do_clique(body, client)
            if pedido is None:
                return
            texto = "Ok! Pode detalhar o problema numa nova mensagem, com a chave do card (ex.: SD-1234)?"
            atualizar(client, pedido["canal"], _ts_da_mensagem(body), [_secao(texto)], texto)
            log.info("sugestao recusada usuario=%s opcoes=%s", pedido["solicitante"], pedido["opcoes"])
        except Exception:
            log.exception("Falha ao tratar 'Nenhum desses'")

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

    log.info("Bot iniciado em Socket Mode; ouvindo apenas o canal %s", config.SLACK_CHANNEL_ID)
    SocketModeHandler(app, config.SLACK_APP_TOKEN).start()
