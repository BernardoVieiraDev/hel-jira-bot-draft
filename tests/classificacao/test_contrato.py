"""
O mesmo contrato para TODAS as estratégias (parametrizado). Para incluir uma estratégia nova,
acrescente-a em ESTRATEGIAS.
"""
import pytest

from helpjira import config
from helpjira.classificacao import Resultado, criar
from helpjira.fluxos import carregar_fluxos

pytest.importorskip("sklearn")

ESTRATEGIAS = [
    ("atual", {"candidatos": True}),
    ("tfidf_logreg", {}),
    ("tfidf_svm", {}),
    ("tfidf_svm", {"calibrado": True}),
    ("bm25", {}),
    ("knn", {}),
    ("hibrido", {"usar_llm": False}),
]
FLUXOS = carregar_fluxos(config.caminho_do_projeto("config/fluxos_itsm.json"))
IDS = {f["id"] for f in FLUXOS}
# Amostra fixa para a checagem de sanidade (3 exemplos por tópico; o "atual" é lento).
AMOSTRA = [(f["id"], e) for f in FLUXOS for e in f["exemplos"][::8]]


@pytest.fixture(scope="module", params=ESTRATEGIAS, ids=[f"{n}{p or ''}" for n, p in ESTRATEGIAS])
def modelo(request):
    nome, params = request.param
    m = criar(nome, **params)
    m.treinar(FLUXOS)
    return m


@pytest.mark.parametrize("texto", ["preciso reprocessar o SD-1", "bom dia pessoal", "o GBD-1 está parado",
                                   "kkkk", "o sistema de vendas caiu"])
def test_resultado_valido(modelo, texto):
    r = modelo.classificar(texto)
    assert isinstance(r, Resultado)
    assert r.flow_id is None or r.flow_id in IDS
    assert r.metodo == modelo.nome
    assert r.ms > 0
    assert all(c in IDS for c, _ in r.candidatos)
    notas = [n for _, n in r.candidatos]
    assert notas == sorted(notas, reverse=True)
    assert len(r.candidatos) <= 5
    assert set(r.como_dict()) == {"flow_id", "etapa", "detalhe", "nota"}


@pytest.mark.parametrize("texto", ["", "   ", ":wave:"])
def test_texto_vazio_nenhuma(modelo, texto):
    assert modelo.classificar(texto).flow_id is None


def test_deterministico(modelo):
    a = modelo.classificar("meu card IAC-55 não muda de status")
    b = modelo.classificar("meu card IAC-55 não muda de status")
    assert (a.flow_id, a.confianca, a.candidatos, a.detalhe) == (b.flow_id, b.confianca, b.candidatos, b.detalhe)


def test_acerta_os_proprios_exemplos(modelo):
    acertos = sum(modelo.classificar(e).flow_id == fid for fid, e in AMOSTRA)
    assert acertos / len(AMOSTRA) >= 0.90
