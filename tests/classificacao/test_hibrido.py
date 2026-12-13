"""Híbrido: zonas alta/cinzenta/baixa e LLM falso (desempate, timeout, desligado)."""
import pytest

from helpjira import config
from helpjira.classificacao import criar
from helpjira.fluxos import carregar_fluxos
from helpjira.llm.cliente import ClienteLLMFalso

pytest.importorskip("sklearn")

FLUXOS = carregar_fluxos(config.caminho_do_projeto("config/fluxos_itsm.json"))


@pytest.fixture(scope="module")
def hibrido():
    m = criar("hibrido", usar_llm=False)
    m.treinar(FLUXOS)
    return m


def test_alta_sem_llm(hibrido):
    r = hibrido.decidir(hibrido.pontuar("preciso reprocessar esse card que travou"), tau_alto=0.0, tau_baixo=0.0)
    assert (r.flow_id, r.zona, r.usou_llm) == ("reprocessamento", "alta", False)


def test_baixa_sem_llm(hibrido):
    r = hibrido.decidir(hibrido.pontuar("bom dia pessoal"), tau_alto=1.01, tau_baixo=1.01)
    assert (r.flow_id, r.zona) == (None, "baixa")
    assert len(r.candidatos) == 5


def test_cinzenta_sem_llm_vira_nenhuma(hibrido):
    r = hibrido.decidir(hibrido.pontuar("preciso reprocessar esse card"), tau_alto=1.01, tau_baixo=0.0)
    assert (r.flow_id, r.zona, r.usou_llm) == (None, "cinzenta", False)


def test_cinzenta_com_llm_escolhe_entre_os_top4(hibrido):
    pontos = hibrido.pontuar("preciso reprocessar esse card")
    top4 = [c for c, _ in hibrido.decidir(pontos, tau_alto=1.01, tau_baixo=1.01).candidatos[:4]]
    falso = ClienteLLMFalso(lambda s, u, schema: {"flow_id": schema["properties"]["flow_id"]["enum"][1],
                                                  "segundo_assunto": "nenhum"})
    hibrido.cliente = falso
    try:
        r = hibrido.decidir(pontos, tau_alto=1.01, tau_baixo=0.0, usar_llm=True)
    finally:
        hibrido.cliente = None
    assert r.flow_id == top4[1] and r.usou_llm and r.etapa == "llm"
    enviados = falso.pedidos[0][2]["properties"]["flow_id"]["enum"]
    assert enviados == top4 + ["nenhum"]  # só os top-4 vão para o LLM


@pytest.mark.parametrize("resposta", [TimeoutError("t"), "json quebrado", {"flow_id": "inventado"}])
def test_llm_falhou_cai_na_baixa(hibrido, resposta):
    hibrido.cliente = ClienteLLMFalso([resposta])
    try:
        r = hibrido.decidir(hibrido.pontuar("preciso reprocessar esse card"), tau_alto=1.01, tau_baixo=0.0,
                            usar_llm=True)
    finally:
        hibrido.cliente = None
    assert r.flow_id is None and r.usou_llm and r.zona == "cinzenta"


def test_classificador_llm_com_cliente_falso():
    m = criar("llm", cliente=ClienteLLMFalso([{"flow_id": "sla_prazo", "confianca": "alta",
                                                "segundo_assunto": "reabrir_chamado"}]))
    m.treinar(FLUXOS)
    r = m.classificar("reabre e me diz o prazo")
    assert (r.flow_id, r.segundo, r.usou_llm) == ("sla_prazo", "reabrir_chamado", True)
    m2 = criar("llm", cliente=ClienteLLMFalso([TimeoutError()]))
    m2.treinar(FLUXOS)
    r2 = m2.classificar("reabre e me diz o prazo")
    assert (r2.flow_id, r2.etapa) == (None, "llm_indisponivel")


def test_caracteristicas_e_pesos_do_ajuste():
    from helpjira.classificacao.hibrido import CARACTERISTICAS
    from helpjira.classificacao.registro import ler_parametros

    pesos = ler_parametros(config.caminho_do_projeto("config/fluxos_itsm.json"))["hibrido"]["pesos"]
    assert set(pesos) == set(CARACTERISTICAS) | {"_intercepto"}


def test_nao_exige_que_os_modelos_concordem(hibrido):
    # v2: a nota final é do combinador; basta passar do tau_alto (não precisa de concordância).
    pontos = hibrido.pontuar("o card ta travdo desde ontem")
    r = hibrido.decidir(pontos, tau_alto=0.0, tau_baixo=0.0)
    assert r.zona == "alta" and r.flow_id is not None
