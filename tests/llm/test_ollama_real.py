"""
U1 e U2 com o Ollama DE VERDADE (marcado `ollama`). Pulado se o servidor não responder.
    python -m pytest -m ollama -s
"""
import time

import pytest

from helpjira import config
from helpjira.fluxos import carregar_fluxos
from helpjira.llm.cliente import ClienteLLM
from helpjira.llm.desempate import desempatar
from helpjira.llm.extracao import extrair_faltantes

pytestmark = pytest.mark.ollama


@pytest.fixture(scope="module")
def cliente():
    pytest.importorskip("ollama")
    c = ClienteLLM()
    if not c.verificar_conexao():
        pytest.skip(f"Ollama não está rodando em {c.host}")
    return c


def test_u1_desempate_real(cliente):
    fluxos = {f["id"]: f for f in carregar_fluxos(config.caminho_do_projeto("config/fluxos_itsm.json"))}
    candidatos = [fluxos[i] for i in ("reabrir_chamado", "concluir_card", "cancelado_automaticamente", "sla_prazo")]
    inicio = time.perf_counter()
    r = desempatar(cliente, "fecharam meu chamado mas o problema continua, volta ele", candidatos)
    print(f"\nU1 em {(time.perf_counter() - inicio) * 1000:.0f} ms: {r}")
    assert r is not None and r[0] == "reabrir_chamado"


def test_u2_extracao_real(cliente):
    auto = {"webhook_url": "x", "parametros": [{"nome": "matricula", "rotulo": "Matrícula", "tipo": "numero"}]}
    inicio = time.perf_counter()
    r = extrair_faltantes(cliente, "troca o aprovador para a matrícula quatro mil e vinte", auto, {})
    print(f"\nU2 em {(time.perf_counter() - inicio) * 1000:.0f} ms: {r}")
    assert r == {"matricula": "4020"}
