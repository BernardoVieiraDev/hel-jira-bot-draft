"""
Classificador "atual" (linha de base): a saída tem de ser IDÊNTICA à de antes da
reorganização em estratégias. O snapshot_atual.json foi gerado com o código original
(tests/classificacao/gerar_snapshot.py) e não deve ser regenerado sem aprovação.
"""
import json
import os

import pytest

from helpjira import config, fluxos

from . import gerar_snapshot

with open(gerar_snapshot.ARQUIVO, encoding="utf-8") as _arq:
    SNAPSHOT = json.load(_arq)


@pytest.fixture(autouse=True)
def fluxos_antigos(monkeypatch):
    """Sempre o config/fluxos.json antigo e o classificador atual, qualquer que seja o .env."""
    monkeypatch.setattr(config, "ARQUIVO_FLUXOS", config.ARQUIVO_FLUXOS_PADRAO)
    monkeypatch.setattr(config, "CLASSIFICADOR", "atual")
    fluxos.limpar_cache()
    yield
    fluxos.limpar_cache()


def test_snapshot_tem_as_mensagens_esperadas():
    assert len(SNAPSHOT) >= 100
    assert os.path.basename(gerar_snapshot.ARQUIVO) == "snapshot_atual.json"


@pytest.mark.parametrize("item", SNAPSHOT, ids=[str(i) for i in range(len(SNAPSHOT))])
def test_resultado_identico(item):
    from helpjira.classificador import classificar

    assert classificar(item["texto"]) == item["resultado"]


@pytest.mark.parametrize("item", SNAPSHOT, ids=[str(i) for i in range(len(SNAPSHOT))])
def test_saida_do_testar_identica(item):
    assert gerar_snapshot.saida_testar(item["texto"]) == item["saida_testar"]
