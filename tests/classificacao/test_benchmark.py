"""Benchmark completo no conjunto legado (lento; rode com: python -m pytest -m benchmark)."""
import json

import pytest

from helpjira import config
from helpjira.classificacao.avaliar import benchmark

pytestmark = pytest.mark.benchmark


def test_benchmark_legado_gera_relatorio(tmp_path):
    pytest.importorskip("sklearn")
    resultados, _ = benchmark(config.caminho_do_projeto("config/fluxos.json"),
                              config.caminho_do_projeto("dados/avaliacao/legado_teste.jsonl"),
                              ["atual", "tfidf_logreg", "bm25", "hibrido"], str(tmp_path), "_t", saida=lambda *a: None)
    assert {"atual", "tfidf_logreg", "bm25", "hibrido H1"} <= set(resultados)
    arquivos = list(tmp_path.glob("benchmark_*_t.*"))
    assert sorted(a.suffix for a in arquivos) == [".json", ".md"]
    dados = json.loads([a for a in arquivos if a.suffix == ".json"][0].read_text(encoding="utf-8"))
    assert 0 <= dados["resultados"]["bm25"]["f1_ic95"][0] <= dados["resultados"]["bm25"]["f1_ic95"][1] <= 1
