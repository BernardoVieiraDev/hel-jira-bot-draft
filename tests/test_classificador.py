"""Classificador: casos documentados (usam o config/fluxos.json real) e normalização."""
import pytest

from helpjira.classificador import CASOS_AUTOTESTE, classificar
from helpjira.texto import normalizar


@pytest.mark.parametrize("texto,fluxo_esperado,etapa_esperada", CASOS_AUTOTESTE)
def test_casos_documentados(texto, fluxo_esperado, etapa_esperada):
    r = classificar(texto)
    assert r["etapa"] == etapa_esperada
    if fluxo_esperado != "*":
        assert r["flow_id"] == fluxo_esperado


@pytest.mark.parametrize("entrada,saida", [
    ("Férias NÃO", "ferias nao"),
    ("IAC-1234!", "iac-1234"),
    ("<@U123> oi :wave:", "oi"),
    ("veja <https://x.com/a|o IAC-99>", "veja o iac-99"),
    ("  muitos    espaços  ", "muitos espacos"),
    ("", ""),
])
def test_normalizar(entrada, saida):
    assert normalizar(entrada) == saida
