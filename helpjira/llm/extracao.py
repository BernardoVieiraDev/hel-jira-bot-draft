"""
U2 — extração de parâmetros que a regex/extração normal não achou.

Só para parâmetros OBRIGATÓRIOS que ficaram vazios. O valor do LLM passa por
validar_parametro() e só PRÉ-PREENCHE o pedido: a pessoa (ou o admin) sempre confirma antes
de disparar. Quem chama deve rebaixar "automatico" para "perguntar" quando algo veio daqui.
"""
from helpjira.llm import prompts
from helpjira.parametros import parametros_da_automacao, validar_parametro


def parametros_faltantes(auto, brutos):
    return [p for p in parametros_da_automacao(auto)
            if p.get("obrigatorio", True) and not (brutos.get(p["nome"]) or "").strip()]


def extrair_faltantes(cliente, texto, auto, brutos):
    """Devolve {nome: valor_validado} só com o que o LLM achou e passou na validação."""
    faltando = parametros_faltantes(auto, brutos)
    if cliente is None or not faltando:
        return {}
    dados = cliente.json(prompts.SISTEMA_EXTRACAO, prompts.usuario_extracao(texto, faltando),
                         prompts.schema_extracao(faltando), uso="extracao")
    if not dados:
        return {}
    achados = {}
    for p in faltando:
        valor = dados.get(p["nome"])
        if valor is None or not str(valor).strip():
            continue
        padronizado, erro = validar_parametro(p, str(valor))
        if not erro and padronizado:
            achados[p["nome"]] = padronizado
    return achados
