"""Fase 2: config/fluxos_itsm.json e conjuntos de avaliação."""
import json

import pytest

from helpjira import config
from helpjira.classificacao import avaliar
from helpjira.fluxos import carregar_fluxos
from helpjira.texto import normalizar

ITSM = config.caminho_do_projeto("config/fluxos_itsm.json")
ANTIGO = config.ARQUIVO_FLUXOS_PADRAO


@pytest.fixture(scope="module")
def itsm():
    return carregar_fluxos(ITSM)


def test_quarenta_topicos_completos(itsm):
    assert len(itsm) == 40
    for f in itsm:
        assert f.get("categoria") and f.get("descricao"), f["id"]
        assert len(f["exemplos"]) >= 20, f["id"]
        assert 3 <= len(f["palavras"]) <= 8, f["id"]
        assert all(3 <= len(e.split()) <= 40 for e in f["exemplos"]), f["id"]


def test_exemplos_nao_se_repetem_entre_topicos(itsm):
    vistos = {}
    for f in itsm:
        for e in f["exemplos"]:
            assert vistos.setdefault(normalizar(e), f["id"]) == f["id"], e


def test_automacoes_copiadas_exatamente(itsm):
    antigo = {f["id"]: f for f in carregar_fluxos(ANTIGO)}
    novo = {f["id"]: f for f in itsm}
    for fid in ("reprocessamento", "concluir_card", "virar_reporter", "aprovador_ferias"):
        assert novo[fid]["automacao"] == antigo[fid]["automacao"], fid
    com_automacao = {f["id"] for f in itsm if "automacao" in f}
    assert com_automacao == {"reprocessamento", "concluir_card", "virar_reporter", "aprovador_ferias"}


def test_fluxos_antigo_intocado():
    # O arquivo antigo continua com os 12 fluxos de sempre (nada foi apagado nem renomeado).
    ids = [f["id"] for f in carregar_fluxos(ANTIGO)]
    assert ids == ["aprovador_ferias", "aprovador_sem_permissao", "reprocessamento", "iac_travado",
                   "cancelado_automaticamente", "aprovacao_dba", "acesso_sailpoint", "fluxo_gbd",
                   "cards_gms_gct", "acesso_jira_gdu", "concluir_card", "virar_reporter"]


def test_verificacao_dos_conjuntos_passa():
    problemas = avaliar.verificar_dados(saida=lambda *a: None)
    assert problemas == []


def test_formato_jsonl():
    itens = avaliar.ler_jsonl(config.caminho_do_projeto("dados/avaliacao/itsm_teste.jsonl"))
    assert len(itens) == 400
    assert sum(1 for i in itens if i["tipo"] == "fora_escopo") == 60
    assert sum(1 for i in itens if i["tipo"] == "multi") == 20
    assert all(json.dumps(i, ensure_ascii=False) for i in itens)
