"""
Fluxos: lê, valida e recarrega o arquivo de fluxos (config.ARQUIVO_FLUXOS; padrão
config/fluxos.json, trocável por FLUXOS_ARQUIVO no .env ou --fluxos no main.py).

obter_fluxos() é o ponto de entrada: devolve a lista atual e recarrega sozinho quando o
arquivo (ou o .env) muda. Se o arquivo novo tiver erro, mantém a versão anterior.
Campos opcionais aceitos além dos obrigatórios: "categoria" e "descricao" (texto).
"""
import json
import logging
import os

from helpjira import config
from helpjira.parametros import validar_config_automacao

log = logging.getLogger(__name__)

_CAMPOS_OBRIGATORIOS = ("id", "titulo", "palavras", "exemplos", "resposta")
_CAMPOS_TEXTO_OPCIONAIS = ("categoria", "descricao")

_cache_fluxos = []
_mtime_fluxos = None
_arquivo_cache = None  # caminho de onde veio o _cache_fluxos (trocar o arquivo força releitura)


def carregar_fluxos(caminho=None):
    """Lê e valida o fluxos.json. Levanta ValueError com mensagem clara se algo estiver errado."""
    caminho = caminho or config.ARQUIVO_FLUXOS
    try:
        with open(caminho, encoding="utf-8") as arq:
            dados = json.load(arq)
    except FileNotFoundError:
        raise ValueError(f"arquivo não encontrado: {caminho}")
    except json.JSONDecodeError as e:
        raise ValueError(f"JSON inválido em {os.path.basename(caminho)} (linha {e.lineno}): {e.msg}")

    if not isinstance(dados, list):
        raise ValueError("o fluxos.json deve ser uma lista [ ... ] de fluxos")
    ids = set()
    for i, fluxo in enumerate(dados, 1):
        if not isinstance(fluxo, dict):
            raise ValueError(f"fluxo nº {i} não é um objeto {{ ... }}")
        faltando = [c for c in _CAMPOS_OBRIGATORIOS if c not in fluxo]
        if faltando:
            raise ValueError(f"fluxo nº {i} ({fluxo.get('id', 'sem id')}) sem os campos: {', '.join(faltando)}")
        for campo in _CAMPOS_TEXTO_OPCIONAIS:
            if campo in fluxo and not isinstance(fluxo[campo], str):
                raise ValueError(f"fluxo {fluxo['id']}: o campo \"{campo}\" deve ser um texto")
        if fluxo["id"] in ids:
            raise ValueError(f"id repetido no fluxos.json: {fluxo['id']}")
        ids.add(fluxo["id"])
        validar_config_automacao(fluxo)
    return dados


def obter_fluxos():
    """
    Devolve a lista de fluxos atual. Se o fluxos.json (ou o .env) mudou desde a última
    leitura, recarrega. Se o arquivo novo estiver com erro, mantém a versão anterior.
    """
    global _cache_fluxos, _mtime_fluxos, _arquivo_cache

    # .env alterado -> relê (para pegar segredos de automações novas sem reiniciar).
    config.atualizar_env()

    if config.ARQUIVO_FLUXOS != _arquivo_cache:  # outro arquivo: começa do zero
        _cache_fluxos, _mtime_fluxos, _arquivo_cache = [], None, config.ARQUIVO_FLUXOS
    try:
        mtime = os.path.getmtime(config.ARQUIVO_FLUXOS)
    except OSError:
        mtime = None
    if mtime != _mtime_fluxos:
        try:
            novos = carregar_fluxos()
        except ValueError as e:
            if not _cache_fluxos:
                raise
            log.error("fluxos.json com erro, mantendo a versão anterior: %s", e)
        else:
            if _mtime_fluxos is not None:
                log.info("fluxos.json recarregado: %d fluxos", len(novos))
            _cache_fluxos = novos
        _mtime_fluxos = mtime
    return _cache_fluxos


def fluxo_por_id(flow_id):
    for fluxo in obter_fluxos():
        if fluxo["id"] == flow_id:
            return fluxo
    return None


def limpar_cache():
    """Esquece os fluxos carregados (usado nos testes, ao trocar config.ARQUIVO_FLUXOS)."""
    global _cache_fluxos, _mtime_fluxos, _arquivo_cache
    _cache_fluxos, _mtime_fluxos, _arquivo_cache = [], None, None
