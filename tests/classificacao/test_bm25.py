"""BM25 Okapi conferido com um corpus mínimo calculado à mão."""
import math

import pytest

from helpjira.classificacao.bm25 import BM25, IndiceBM25


def test_nota_calculada_a_mao():
    # 3 documentos, média de tamanho = (2 + 2 + 4) / 3 = 8/3
    docs = [["a", "b"], ["b", "c"], ["c", "c", "c", "d"]]
    k1, b = 1.5, 0.75
    idx = IndiceBM25(docs, k1, b)
    media = 8 / 3
    idf_a = math.log(1 + (3 - 1 + 0.5) / (1 + 0.5))   # "a" em 1 doc
    idf_c = math.log(1 + (3 - 2 + 0.5) / (2 + 0.5))   # "c" em 2 docs

    def termo(idf, tf, tamanho):
        return idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * tamanho / media))

    notas = idx.notas(["a", "c"])
    assert notas[0] == pytest.approx(termo(idf_a, 1, 2))
    assert notas[1] == pytest.approx(termo(idf_c, 1, 2))
    assert notas[2] == pytest.approx(termo(idf_c, 3, 4))
    # termo repetido na consulta conta uma vez; termo desconhecido não pontua
    assert idx.notas(["a", "a", "zzz"]) == pytest.approx([termo(idf_a, 1, 2), 0.0, 0.0])


def test_classificador_bm25_maximo_e_confianca():
    fluxos = [
        {"id": "x", "titulo": "Assunto X", "palavras": [], "resposta": "r", "exemplos": ["reprocessar integracao falhou"]},
        {"id": "y", "titulo": "Assunto Y", "palavras": [], "resposta": "r", "exemplos": ["senha expirou bloqueada"]},
    ]
    m = BM25()
    m.treinar(fluxos)
    r = m.classificar("a integração falhou, reprocessar")
    assert r.flow_id == "x" and r.confianca == pytest.approx(1.0)
    assert r.detalhe == "reprocessar integracao falhou"
    assert m.classificar("bom dia").flow_id is None
    m2 = BM25(minimo=100.0)
    m2.treinar(fluxos)
    assert m2.classificar("reprocessar integracao falhou").flow_id is None


def test_agregacao_invalida():
    with pytest.raises(ValueError):
        BM25(agregacao="media").treinar([])


def test_zona_cinzenta_com_llm():
    from helpjira.llm.cliente import ClienteLLMFalso

    fluxos = [
        {"id": "x", "titulo": "X", "palavras": [], "resposta": "r", "exemplos": ["reprocessar integracao falhou"]},
        {"id": "y", "titulo": "Y", "palavras": [], "resposta": "r", "exemplos": ["senha expirada bloqueada"]},
    ]
    falso = ClienteLLMFalso([{"flow_id": "y", "segundo_assunto": "nenhum"}])
    m = BM25(cliente=falso, minimo=100.0, tau_cinza=0.5, usar_llm=True)  # mínimo alto: tudo seria rejeitado
    m.treinar(fluxos)
    r = m.classificar("integracao falhou de novo")
    assert (r.flow_id, r.zona, r.usou_llm, r.etapa) == ("y", "cinzenta", True, "llm")
    sem_llm = BM25(minimo=100.0, tau_cinza=0.5, usar_llm=False)
    sem_llm.treinar(fluxos)
    r2 = sem_llm.classificar("integracao falhou de novo")
    assert (r2.flow_id, r2.zona, r2.usou_llm) == (None, "cinzenta", False)
