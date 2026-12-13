"""
Registro das estratégias e escolha pela configuração.

- CLASSIFICADORES: nome -> "módulo:Classe" (importado só quando usado, para o "atual"
  funcionar sem scikit-learn/ollama instalados).
- criar(nome, **params): instancia a estratégia.
- obter_classificador(): a estratégia de config.CLASSIFICADOR, já treinada com obter_fluxos()
  e com os parâmetros de config/classificacao.json (por arquivo de fluxos). Retreina sozinha
  quando os fluxos ou o classificacao.json mudam. O treino novo roda por inteiro e só então
  troca o modelo (troca atômica); se o treino falhar, mantém o anterior e loga ERROR.
"""
import importlib
import json
import logging
import os
import threading
import time

from helpjira import config
from helpjira.fluxos import obter_fluxos

log = logging.getLogger(__name__)

CLASSIFICADORES = {
    "atual": "helpjira.classificacao.atual:Atual",
    "tfidf_logreg": "helpjira.classificacao.tfidf_logreg:TfidfLogReg",
    "tfidf_svm": "helpjira.classificacao.tfidf_svm:TfidfSVM",
    "bm25": "helpjira.classificacao.bm25:BM25",
    "knn": "helpjira.classificacao.knn:KNN",
    "hibrido": "helpjira.classificacao.hibrido:Hibrido",
    "llm": "helpjira.classificacao.llm:ClassificadorLLM",
}

_trava = threading.Lock()
_atual = {"chave": None, "modelo": None, "fluxos": None}


def nomes_validos():
    return tuple(CLASSIFICADORES)


def validar_nome(nome):
    if nome not in CLASSIFICADORES:
        raise ValueError(f"classificador desconhecido: {nome!r}. Use um destes: {', '.join(CLASSIFICADORES)}")


def classe(nome):
    validar_nome(nome)
    modulo, nome_classe = CLASSIFICADORES[nome].split(":")
    return getattr(importlib.import_module(modulo), nome_classe)


def criar(nome, **params):
    return classe(nome)(**params)


def _mtime(caminho):
    try:
        return os.path.getmtime(caminho)
    except OSError:
        return None


def ler_parametros(arquivo_fluxos=None, caminho=None):
    """Parâmetros ajustados para um arquivo de fluxos: {"tfidf_logreg": {...}, ...} (vazio se não houver)."""
    caminho = caminho or config.ARQUIVO_CLASSIFICACAO
    arquivo_fluxos = os.path.basename(arquivo_fluxos or config.ARQUIVO_FLUXOS)
    if not os.path.isfile(caminho):
        return {}
    with open(caminho, encoding="utf-8") as arq:
        return json.load(arq).get(arquivo_fluxos, {})


def parametros_para(nome, todos):
    """Parâmetros de uma estratégia; o híbrido recebe também os dos métodos que ele combina."""
    params = dict(todos.get(nome, {}))
    params.pop("_ajuste", None)  # informações do ajuste (não são parâmetros)
    if nome == "hibrido":
        for chave, metodo in (("params_bm25", "bm25"), ("params_lr", "tfidf_logreg"), ("params_svm", "tfidf_svm")):
            if chave not in params:
                base = dict(todos.get(metodo, {}))
                base.pop("_ajuste", None)
                params[chave] = base
    return params


def obter_classificador():
    """Estratégia configurada, treinada e atualizada (ver docstring do módulo)."""
    nome = config.CLASSIFICADOR
    validar_nome(nome)
    fluxos = obter_fluxos()
    # A lista de fluxos só é trocada quando o arquivo é recarregado: compara a identidade
    # (guardamos a referência, então o id não pode ser reaproveitado por outra lista).
    chave = (nome, config.ARQUIVO_FLUXOS, _mtime(config.ARQUIVO_CLASSIFICACAO))
    if _atual["chave"] == chave and _atual["fluxos"] is fluxos:
        return _atual["modelo"]
    with _trava:
        if _atual["chave"] == chave and _atual["fluxos"] is fluxos:
            return _atual["modelo"]
        inicio = time.perf_counter()
        try:
            params = parametros_para(nome, ler_parametros())
            modelo = criar(nome, **params)
            modelo.treinar(fluxos)
        except Exception:
            if _atual["modelo"] is None or _atual["chave"][0] != nome:
                raise
            log.exception("Falha ao treinar o classificador %s; mantendo o modelo anterior", nome)
            _atual.update(chave=chave, fluxos=fluxos)  # não tenta de novo a cada mensagem
            return _atual["modelo"]
        segundos = time.perf_counter() - inicio
        if _atual["modelo"] is not None or nome != "atual":
            log.info("classificador %s treinado com %d fluxos em %.2f s", nome, len(fluxos), segundos)
        _atual.update(chave=chave, modelo=modelo, fluxos=fluxos)  # troca atômica
        return modelo


def limpar_cache():
    """Esquece o modelo treinado (usado nos testes)."""
    with _trava:
        _atual.update(chave=None, modelo=None, fluxos=None)
