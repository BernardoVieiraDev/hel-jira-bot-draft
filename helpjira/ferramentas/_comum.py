"""Partes comuns das ferramentas."""
import datetime
import difflib
import json
import os

from helpjira import config
from helpjira.texto import normalizar

PASTA_REVISAO = os.path.join(config.PASTA, "dados", "revisao")
CONJUNTOS_AVALIACAO = ("dados/avaliacao/itsm_validacao.jsonl", "dados/avaliacao/itsm_teste.jsonl",
                       "dados/avaliacao/legado_teste.jsonl")


def cliente_offline(cliente=None):
    """Ferramentas usam o Ollama mesmo com LLM_ATIVO=0 (são comandos explícitos)."""
    if cliente is not None:
        return cliente
    from helpjira.llm.cliente import ClienteLLM

    c = ClienteLLM()
    if not c.verificar_conexao():
        raise SystemExit(f"Ollama não respondeu em {c.host}. Suba o Ollama (ollama serve) e tente de novo.")
    return c


def frases_de_avaliacao():
    textos = []
    for rel in CONJUNTOS_AVALIACAO:
        caminho = config.caminho_do_projeto(rel)
        if os.path.isfile(caminho):
            with open(caminho, encoding="utf-8") as arq:
                textos += [normalizar(json.loads(l)["texto"]) for l in arq if l.strip()]
    return textos


def parecida(texto, lista, limiar=0.85):
    t = normalizar(texto)
    return any(difflib.SequenceMatcher(None, t, o).ratio() >= limiar for o in lista)


def gravar_revisao(nome, dados):
    os.makedirs(PASTA_REVISAO, exist_ok=True)
    caminho = os.path.join(PASTA_REVISAO, f"{nome}_{datetime.date.today().isoformat()}.json")
    with open(caminho, "w", encoding="utf-8") as arq:
        json.dump(dados, arq, ensure_ascii=False, indent=2)
    return caminho
