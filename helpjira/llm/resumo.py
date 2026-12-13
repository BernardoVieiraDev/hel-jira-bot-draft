"""
U4 — resumo para o admin. Só no modo "admin" e só para mensagens com mais de 300
caracteres. A mensagem original continua visível; o resumo tem no máximo 200 caracteres.
"""
from helpjira.llm import prompts

MINIMO_CARACTERES = 300
MAXIMO_RESUMO = 200


def resumir(cliente, texto):
    """Uma linha "resumo — pedido: ..." (≤ 200 caracteres) ou None."""
    if cliente is None or len(texto or "") <= MINIMO_CARACTERES:
        return None
    dados = cliente.json(prompts.SISTEMA_RESUMO, prompts.usuario_resumo(texto), prompts.SCHEMA_RESUMO, uso="resumo")
    if not dados:
        return None
    linha = dados["resumo"].strip()
    if dados["pedido"].strip():
        linha += f" — pedido: {dados['pedido'].strip()}"
    linha = " ".join(linha.split())
    return linha if len(linha) <= MAXIMO_RESUMO else linha[:MAXIMO_RESUMO - 1].rstrip() + "…"
