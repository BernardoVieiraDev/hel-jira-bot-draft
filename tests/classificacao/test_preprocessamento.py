"""Pré-processamento comum dos métodos de ML."""
import pytest

from helpjira.classificacao.preprocessamento import amostras_de_treino, preprocessar, tokens


@pytest.mark.parametrize("entrada,saida", [
    ("Preciso reprocessar o SD-4410", "preciso reprocessar card_sd"),
    ("o IAC-2231 e o GMUD-88", "card_iac card_gmud"),
    ("aguardando há 3 dias", "aguardando ha 0 dias"),
    ("o aprovador NÃO consegue aprovar", "aprovador nao consegue aprovar"),
    ("<@U123> pedido de acesso :wave:", "pedido acesso"),
    ("", ""),
])
def test_preprocessar(entrada, saida):
    assert preprocessar(entrada) == saida


def test_nao_remove_negacao_nem_sem():
    assert tokens("não tenho acesso, sem retorno") == ["nao", "tenho", "acesso", "sem", "retorno"]


def test_amostras_incluem_exemplos_palavras_titulo_descricao():
    fluxos = [{"id": "x", "titulo": "Título", "descricao": "Descrição", "palavras": ["chave"],
               "exemplos": ["um exemplo", "outro"], "resposta": "r"}]
    textos, rotulos = amostras_de_treino(fluxos)
    assert textos == ["um exemplo", "outro", "chave", "Título", "Descrição"]
    assert rotulos == ["x"] * 5
