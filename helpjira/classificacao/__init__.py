"""
Classificação de mensagens em fluxos, com estratégias intercambiáveis (padrão Strategy).

    from helpjira.classificacao import obter_classificador
    r = obter_classificador().classificar("preciso reprocessar o SD-1")
    r.flow_id, r.confianca, r.candidatos, r.como_dict()

Estratégias: atual (linha de base), tfidf_logreg, tfidf_svm, bm25, knn, hibrido, llm.
Escolha: CLASSIFICADOR no .env (ou --classificador no main.py). Parâmetros ajustados:
config/classificacao.json. Benchmark: python -m helpjira.classificacao.avaliar.
"""
from helpjira.classificacao.base import Classificador, Resultado
from helpjira.classificacao.registro import CLASSIFICADORES, criar, obter_classificador

__all__ = ["Classificador", "Resultado", "CLASSIFICADORES", "criar", "obter_classificador"]
