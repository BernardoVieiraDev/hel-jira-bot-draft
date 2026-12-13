"""Fase 1: arquivo de fluxos configurável (FLUXOS_ARQUIVO, --fluxos) e --classificador."""
import json
import os
import subprocess
import sys

import pytest

import main
from helpjira import config, fluxos

RAIZ = config.PASTA


def _fluxo(fid, palavra):
    return {"id": fid, "titulo": f"Fluxo {fid}", "palavras": [palavra], "exemplos": [], "resposta": "r"}


@pytest.fixture
def arquivo_outro(tmp_path):
    arq = tmp_path / "outros.json"
    arq.write_text(json.dumps([_fluxo("fluxo_do_outro_arquivo", "banana azul")]), encoding="utf-8")
    return arq


def test_sem_variavel_usa_o_padrao():
    padrao = os.path.join(RAIZ, "config", "fluxos.json")
    assert config.ARQUIVO_FLUXOS_PADRAO == padrao
    assert config.arquivo_fluxos_do_ambiente("") == padrao
    assert config.arquivo_fluxos_do_ambiente("   ") == padrao


def test_caminho_relativo_e_absoluto(tmp_path):
    assert config.arquivo_fluxos_do_ambiente("config/fluxos_itsm.json") == \
        os.path.join(RAIZ, "config", "fluxos_itsm.json")
    absoluto = str(tmp_path / "x.json")
    assert config.arquivo_fluxos_do_ambiente(absoluto) == absoluto


def test_obter_fluxos_troca_de_arquivo_sem_reiniciar(arquivo_outro, monkeypatch):
    fluxos.limpar_cache()
    monkeypatch.setattr(config, "ARQUIVO_FLUXOS", config.ARQUIVO_FLUXOS_PADRAO)
    ids_padrao = {f["id"] for f in fluxos.obter_fluxos()}
    assert "reprocessamento" in ids_padrao
    monkeypatch.setattr(config, "ARQUIVO_FLUXOS", str(arquivo_outro))
    assert [f["id"] for f in fluxos.obter_fluxos()] == ["fluxo_do_outro_arquivo"]
    fluxos.limpar_cache()


def test_campos_opcionais_categoria_e_descricao(tmp_path):
    f = _fluxo("a", "x")
    f.update(categoria="Acessos", descricao="Uma descrição.")
    arq = tmp_path / "f.json"
    arq.write_text(json.dumps([f]), encoding="utf-8")
    assert fluxos.carregar_fluxos(str(arq))[0]["descricao"] == "Uma descrição."
    f["descricao"] = ["não é texto"]
    arq.write_text(json.dumps([f]), encoding="utf-8")
    with pytest.raises(ValueError, match="descricao"):
        fluxos.carregar_fluxos(str(arq))


def test_aplicar_opcoes(arquivo_outro, monkeypatch):
    monkeypatch.setattr(config, "ARQUIVO_FLUXOS", config.ARQUIVO_FLUXOS_PADRAO)
    monkeypatch.setattr(config, "CLASSIFICADOR", "atual")
    resto = main.aplicar_opcoes(["--fluxos", str(arquivo_outro), "--classificador", "atual", "--testar", "oi"])
    assert resto == ["--testar", "oi"]
    assert config.ARQUIVO_FLUXOS == str(arquivo_outro)
    with pytest.raises(SystemExit, match="classificador desconhecido"):
        main.aplicar_opcoes(["--classificador", "nao_existe", "--testar", "oi"])
    with pytest.raises(SystemExit, match="não encontrado"):
        main.aplicar_opcoes(["--fluxos", "config/nao_existe.json", "--testar", "oi"])


def _testar(*args, env_extra=None):
    env = {k: v for k, v in os.environ.items() if k not in ("FLUXOS_ARQUIVO", "CLASSIFICADOR")}
    env.update(env_extra or {})
    r = subprocess.run([sys.executable, "main.py", *args], cwd=RAIZ, env=env,
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    return r


def test_testar_com_variavel_de_ambiente_usa_o_outro_arquivo(arquivo_outro):
    r = _testar("--classificador", "atual", "--testar", "tenho uma banana azul",
                env_extra={"FLUXOS_ARQUIVO": str(arquivo_outro)})
    assert r.returncode == 0, r.stderr
    assert "Fluxo    : fluxo_do_outro_arquivo" in r.stdout


def test_testar_com_opcao_fluxos_usa_o_outro_arquivo(arquivo_outro):
    r = _testar("--fluxos", str(arquivo_outro), "--classificador", "atual", "--testar", "tenho uma banana azul")
    assert r.returncode == 0, r.stderr
    assert "Fluxo    : fluxo_do_outro_arquivo" in r.stdout


@pytest.fixture
def bot_json(tmp_path, monkeypatch):
    arq = tmp_path / "bot.json"
    monkeypatch.setattr(config, "ARQUIVO_CONFIG_BOT", str(arq))
    monkeypatch.setattr(config, "_cache_bot", {"mtime": None, "dados": {}})
    for v in ("FLUXOS_ARQUIVO", "CLASSIFICADOR", "LLM_ATIVO", "OLLAMA_HOST", "OLLAMA_MODELO", "LLM_TIMEOUT"):
        monkeypatch.delenv(v, raising=False)
    return arq


def test_bot_json_decide_quando_nao_ha_variavel(bot_json, monkeypatch):
    assert config.arquivo_fluxos_do_ambiente() == config.ARQUIVO_FLUXOS_PADRAO  # sem arquivo: padrão
    assert config._escolher("CLASSIFICADOR", "classificador", "atual") == "atual"
    assert config.config_llm()["ativo"] is False
    bot_json.write_text(json.dumps({"fluxos_arquivo": "config/fluxos_itsm.json", "classificador": "bm25",
                                    "llm": {"ativo": True, "modelo": "outro", "timeout": 30}}), encoding="utf-8")
    assert config.arquivo_fluxos_do_ambiente() == os.path.join(RAIZ, "config", "fluxos_itsm.json")
    assert config._escolher("CLASSIFICADOR", "classificador", "atual") == "bm25"
    llm = config.config_llm()
    assert (llm["ativo"], llm["modelo"], llm["timeout"], llm["host"]) == (True, "outro", 30.0, "http://localhost:11434")
    # variável definida (terminal ou .env) ainda tem prioridade
    monkeypatch.setenv("CLASSIFICADOR", "knn")
    monkeypatch.setenv("LLM_ATIVO", "0")
    assert config._escolher("CLASSIFICADOR", "classificador", "atual") == "knn"
    assert config.config_llm()["ativo"] is False


def test_bot_json_invalido_da_erro_claro(bot_json):
    bot_json.write_text("{ isso não é json", encoding="utf-8")
    with pytest.raises(RuntimeError, match="bot.json inválido"):
        config.config_bot()


def test_bot_json_do_projeto_e_valido():
    with open(os.path.join(RAIZ, "config", "bot.json"), encoding="utf-8") as arq:
        dados = json.load(arq)
    from helpjira.classificacao.registro import nomes_validos

    assert dados["classificador"] in nomes_validos()
    assert os.path.isfile(config.caminho_do_projeto(dados["fluxos_arquivo"]))
