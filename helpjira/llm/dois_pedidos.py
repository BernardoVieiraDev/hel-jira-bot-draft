"""
U3 — mensagem com dois pedidos. O classificador aponta dois tópicos fortes; o LLM confirma
se são mesmo dois pedidos e devolve um trecho de cada. O bot então pergunta qual tratar
primeiro (botões); nada é decidido pelo LLM.
"""
from helpjira.llm import prompts


def confirmar_dois_pedidos(cliente, texto, fluxo_a, fluxo_b):
    """Devolve {"trecho_a": ..., "trecho_b": ...} se o LLM confirmar; senão None."""
    if cliente is None or fluxo_a is None or fluxo_b is None:
        return None
    dados = cliente.json(prompts.SISTEMA_DOIS_PEDIDOS, prompts.usuario_dois_pedidos(texto, fluxo_a, fluxo_b),
                         prompts.SCHEMA_DOIS_PEDIDOS, uso="dois_pedidos")
    if not dados or not dados.get("dois_pedidos"):
        return None
    return {"trecho_a": dados["trecho_a"].strip()[:100], "trecho_b": dados["trecho_b"].strip()[:100]}
