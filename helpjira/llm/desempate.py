"""
U1 — desempate da classificação. Só na zona cinzenta do híbrido: o LLM recebe SÓ os
top-4 candidatos (id + título + descrição) e escolhe um ou "nenhum".
A saída é validada: o id precisa estar entre os candidatos.
"""
from helpjira.llm import prompts


def desempatar(cliente, texto, candidatos):
    """
    candidatos: lista de fluxos (dicts) — no máximo 4.
    Devolve (flow_id | None, segundo_assunto | None), ou None se o LLM falhou (timeout,
    JSON inválido, desligado...), caso em que quem chamou segue sem LLM.
    """
    candidatos = list(candidatos)[:4]
    ids = [f["id"] for f in candidatos]
    if cliente is None or not ids:
        return None
    dados = cliente.json(prompts.SISTEMA_DESEMPATE, prompts.usuario_desempate(texto, candidatos),
                         prompts.schema_desempate(ids), uso="desempate")
    if dados is None:
        return None
    escolhido = dados.get("flow_id")
    segundo = dados.get("segundo_assunto")
    escolhido = escolhido if escolhido in ids else None
    segundo = segundo if segundo in ids and segundo != escolhido else None
    return escolhido, segundo
