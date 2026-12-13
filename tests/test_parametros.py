"""Parâmetros das automações e validação do bloco "automacao" (sem Slack, sem Jira)."""
import json

import pytest

from helpjira.fluxos import carregar_fluxos
from helpjira.parametros import (
    extrair_cards,
    extrair_parametros,
    modo_da_automacao,
    validar_parametro,
    validar_parametros,
)

FERIAS = {
    "webhook_url": "https://exemplo",
    "parametros": [
        {"nome": "card", "tipo": "card", "projetos": ["SD"]},
        {"nome": "matricula", "tipo": "numero", "regex": r"matr[ií]cula\D{0,3}(\d+)"},
        {"nome": "retorno", "tipo": "data", "obrigatorio": False},
    ],
}


def test_extrair_cards_sem_repetir():
    assert extrair_cards("ver SD-1, sd-1 e e-mail COVID e IAC-22") == ["SD-1", "IAC-22"]


def test_extrai_e_valida_tudo_da_mensagem():
    texto = "troca o aprovador do IAC-1 e SD-77 para matrícula: 445566, volta 05/01/2027"
    valores, erros = validar_parametros(FERIAS, extrair_parametros(FERIAS, texto))
    assert erros == {}
    assert valores == {"card": "SD-77", "matricula": "445566", "retorno": "2027-01-05"}


def test_card_de_outro_projeto_explica_o_erro():
    valores, erros = validar_parametros(FERIAS, extrair_parametros(FERIAS, "do IAC-1 matricula 1"))
    assert erros == {"card": "O card precisa ser do projeto SD."}


def test_faltando_obrigatorios():
    _, erros = validar_parametros(FERIAS, extrair_parametros(FERIAS, "troca o aprovador"))
    assert set(erros) == {"card", "matricula"}


@pytest.mark.parametrize("param,valor,esperado", [
    ({"tipo": "data"}, "31/02/2027", ("31/02/2027", "Use uma data válida no formato dd/mm/aaaa.")),
    ({"tipo": "data"}, "2027-01-05", ("2027-01-05", None)),
    ({"tipo": "opcoes", "opcoes": ["Alta", "Média"]}, "media", ("Média", None)),
    ({"tipo": "numero"}, "12a", ("12a", "Digite só números.")),
    ({"tipo": "card", "projetos": ["sd"]}, "sd-9", ("SD-9", None)),
    ({"tipo": "card"}, "SD9", ("SD9", "Use o formato PROJETO-123 (ex.: SD-1234).")),
    ({"tipo": "texto", "obrigatorio": False}, "", ("", None)),
    ({"tipo": "texto"}, "", ("", "Campo obrigatório.")),
])
def test_validar_parametro(param, valor, esperado):
    assert validar_parametro(param, valor) == esperado


def test_modo_padrao_e_compatibilidade_com_confirmar():
    assert modo_da_automacao({"webhook_url": "x"}) == "perguntar"
    assert modo_da_automacao({"webhook_url": "x", "confirmar": False}) == "automatico"
    assert modo_da_automacao({"webhook_url": "x", "modo": "admin"}) == "admin"


@pytest.mark.parametrize("automacao,trecho_do_erro", [
    ({"modo": "xpto"}, '"modo" inválido'),
    ({"parametros": [{"nome": "x", "tipo": "xpto"}]}, "tipo inválido"),
    ({"parametros": [{"nome": "usuario"}]}, "é reservado"),
    ({"parametros": [{"nome": "a"}, {"nome": "a"}]}, "repetido"),
    ({"parametros": [{"nome": "p", "tipo": "opcoes"}]}, 'não tem a lista "opcoes"'),
    ({"parametros": [{"nome": "p", "regex": "("}]}, "regex inválida"),
])
def test_fluxos_json_invalido_da_erro_claro(tmp_path, automacao, trecho_do_erro):
    fluxo = {"id": "f", "titulo": "t", "palavras": [], "exemplos": [], "resposta": "r", "automacao": automacao}
    arq = tmp_path / "fluxos.json"
    arq.write_text(json.dumps([fluxo]), encoding="utf-8")
    with pytest.raises(ValueError, match=trecho_do_erro):
        carregar_fluxos(str(arq))
