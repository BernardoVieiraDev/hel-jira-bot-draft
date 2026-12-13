"""
Os testes não dependem do config/bot.json nem do .env: cada teste começa com a configuração
original (config/fluxos.json + classificador "atual", LLM desligado). Testes que precisam de
outra configuração mudam com monkeypatch.
"""
import pytest

from helpjira import config, fluxos
from helpjira.classificacao import registro
from helpjira.llm import cliente


@pytest.fixture(autouse=True)
def configuracao_original(monkeypatch):
    monkeypatch.setattr(config, "ARQUIVO_FLUXOS", config.ARQUIVO_FLUXOS_PADRAO)
    monkeypatch.setattr(config, "CLASSIFICADOR", "atual")
    monkeypatch.setenv("LLM_ATIVO", "0")
    fluxos.limpar_cache()
    registro.limpar_cache()
    cliente.definir_cliente(None)
    yield
    fluxos.limpar_cache()
    registro.limpar_cache()
    cliente.definir_cliente(None)
