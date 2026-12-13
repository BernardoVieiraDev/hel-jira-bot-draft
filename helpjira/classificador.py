"""
Atalho de compatibilidade. A classificação agora fica em helpjira/classificacao/
(estratégias); o algoritmo original está, sem mudança, em helpjira/classificacao/atual.py.

classificar(texto) usa a estratégia configurada (CLASSIFICADOR, padrão "atual") e devolve
o dict antigo: flow_id, etapa, detalhe, nota.
"""
from helpjira.classificacao.atual import (  # noqa: F401 (reexportados)
    CASOS_AUTOTESTE,
    buscar_por_exemplos,
    buscar_por_palavras,
)
from helpjira.classificacao.registro import obter_classificador


def classificar(texto):
    """Classifica uma mensagem (texto bruto) e retorna um dicionário com o resultado."""
    return obter_classificador().classificar(texto).como_dict()
