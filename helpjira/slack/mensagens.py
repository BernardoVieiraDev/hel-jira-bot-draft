"""
Mensagens do Slack (Block Kit): respostas, resumo de parâmetros, botões e formulário (modal).
Só monta estruturas; quem envia é o slack/app.py.
"""
from helpjira import config
from helpjira.config import RESPOSTA_PADRAO
from helpjira.fluxos import fluxo_por_id
from helpjira.parametros import (
    automacao_do_fluxo,
    modo_da_automacao,
    parametros_da_automacao,
    validar_parametro,
)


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


def blocos_pedido(fluxo, valores, erros, pid, sugeridos=None, assunto_do_llm=False):
    """
    Mensagem para quem pediu: resposta do fluxo + resumo dos parâmetros + botões.
    sugeridos: nomes de parâmetros preenchidos pelo assistente (LLM), que a pessoa deve conferir.
    assunto_do_llm: o assunto foi escolhido pelo assistente (LLM); a pessoa confirma.
    """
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

    blocos = [
        _secao(cabecalho_fluxo(fluxo)),
        _secao(com_resumo(texto, auto, valores, erros)),
    ]
    if assunto_do_llm:
        blocos.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
                       ":robot_face: O assistente identificou este assunto. Confira se é isso antes de executar."}]})
    if sugeridos:
        rotulos = [rotulo(p) for p in parametros_da_automacao(auto) if p["nome"] in sugeridos]
        blocos.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
                       ":robot_face: Preenchi pela sua mensagem (confira antes de executar): " + ", ".join(rotulos)}]})
    blocos.append({"type": "actions", "elements": botoes})
    return blocos


def blocos_sugestoes(texto, opcoes, pid, nenhum=True):
    """
    Botões de escolha de assunto ("Você quis dizer…?" e "dois pedidos").
    opcoes: [(flow_id, título)]. O valor de cada botão é "pid|flow_id".
    """
    botoes = [_botao(titulo[:75], f"sugestao_escolher_{i}", f"{pid}|{fid}") for i, (fid, titulo) in enumerate(opcoes)]
    if nenhum:
        botoes.append(_botao("Nenhum desses", "sugestao_nenhum", pid))
    return [_secao(texto), {"type": "actions", "elements": botoes}]


def blocos_admin(fluxo, pedido, valores, pid, resumo=None):
    """Mensagem no canal de administradores, com Aprovar / Editar / Recusar."""
    auto = automacao_do_fluxo(fluxo)
    trecho = (pedido.get("texto") or "").replace("\n", " ")[:300]
    texto = (
        f":lock: *Pedido aguardando aprovação: {fluxo['titulo']}*\n"
        f"Pedido por <@{pedido['solicitante']}> em <#{pedido['canal']}>\n"
        f"> {trecho}"
    )
    if resumo:
        texto += f"\n:robot_face: _Resumo (assistente):_ {resumo}"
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


def eh_admin(usuario):
    """Sem lista em SLACK_ADMIN_IDS, quem está no canal de admins (e vê o botão) pode aprovar."""
    ids = config.ids_admin()
    return not ids or usuario in ids
