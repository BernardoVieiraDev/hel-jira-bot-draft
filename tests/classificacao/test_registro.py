"""Registro: escolha pela configuração, retreino quando os fluxos mudam e troca atômica."""
import json
import os
import time

import pytest

from helpjira import config, fluxos
from helpjira.classificacao import registro


def _fluxo(fid, exemplos):
    return {"id": fid, "titulo": f"Fluxo {fid}", "palavras": [fid], "exemplos": exemplos, "resposta": "r"}


@pytest.fixture
def arquivo(tmp_path, monkeypatch):
    arq = tmp_path / "f.json"
    arq.write_text(json.dumps([_fluxo("a", ["reprocessar integracao"]), _fluxo("b", ["senha expirada"])]),
                   encoding="utf-8")
    monkeypatch.setattr(config, "ARQUIVO_FLUXOS", str(arq))
    monkeypatch.setattr(config, "ARQUIVO_CLASSIFICACAO", str(tmp_path / "nao_existe.json"))
    monkeypatch.setattr(config, "CLASSIFICADOR", "bm25")
    fluxos.limpar_cache()
    registro.limpar_cache()
    yield arq
    fluxos.limpar_cache()
    registro.limpar_cache()


def _regravar(arq, lista):
    arq.write_text(json.dumps(lista), encoding="utf-8")
    t = time.time() + 5
    os.utime(arq, (t, t))  # garante mtime diferente


def test_nome_invalido(monkeypatch):
    monkeypatch.setattr(config, "CLASSIFICADOR", "nao_existe")
    with pytest.raises(ValueError, match="Use um destes"):
        registro.obter_classificador()


def test_reutiliza_e_retreina_quando_os_fluxos_mudam(arquivo):
    m1 = registro.obter_classificador()
    assert registro.obter_classificador() is m1
    assert m1.classificar("senha expirada").flow_id == "b"
    _regravar(arquivo, [_fluxo("a", ["reprocessar integracao"]), _fluxo("c", ["senha expirada"])])
    m2 = registro.obter_classificador()
    assert m2 is not m1 and m2.classificar("senha expirada").flow_id == "c"


def test_treino_com_falha_mantem_o_anterior(arquivo, monkeypatch, caplog):
    m1 = registro.obter_classificador()
    original = registro.criar

    def quebra(nome, **params):
        modelo = original(nome, **params)
        modelo.treinar = lambda f: (_ for _ in ()).throw(RuntimeError("treino falhou"))
        return modelo

    monkeypatch.setattr(registro, "criar", quebra)
    _regravar(arquivo, [_fluxo("x", ["outra coisa"])])
    assert registro.obter_classificador() is m1
    assert "mantendo o modelo anterior" in caplog.text


def test_parametros_do_arquivo_de_configuracao(arquivo, tmp_path, monkeypatch):
    params = tmp_path / "classificacao.json"
    params.write_text(json.dumps({"f.json": {"bm25": {"k1": 2.0, "minimo": 99.0, "_ajuste": {"x": 1}}}}),
                      encoding="utf-8")
    monkeypatch.setattr(config, "ARQUIVO_CLASSIFICACAO", str(params))
    m = registro.obter_classificador()
    assert m.params["k1"] == 2.0 and m.params["minimo"] == 99.0
    assert m.classificar("senha expirada").flow_id is None  # mínimo alto rejeita tudo
