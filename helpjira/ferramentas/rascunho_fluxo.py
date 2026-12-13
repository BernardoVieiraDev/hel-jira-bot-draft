"""
Gera o RASCUNHO de um tópico novo (palavras, exemplos, resposta) para um humano revisar e colar.

    python -m helpjira.ferramentas.rascunho_fluxo "descrição do novo tópico"

Grava em dados/revisao/rascunho_<id>_<data>.json. Nunca escreve no fluxos_*.json.
"""
import argparse
import re
import sys

from helpjira.ferramentas._comum import cliente_offline, gravar_revisao
from helpjira.llm import prompts


def rascunhar(descricao, cliente=None):
    dados = cliente_offline(cliente).json(prompts.SISTEMA_RASCUNHO_FLUXO,
                                          f"Descrição do tópico:\n\"\"\"{prompts.limpar_para_llm(descricao)}\"\"\"",
                                          prompts.SCHEMA_RASCUNHO_FLUXO, uso="rascunho_fluxo")
    if not dados:
        raise SystemExit("O LLM não devolveu um rascunho válido.")
    dados["id"] = re.sub(r"[^a-z0-9_]", "_", dados["id"].lower()).strip("_") or "novo_topico"
    return {"gerado_por_llm": True, "aviso": "Rascunho: revise tudo antes de colar no arquivo de fluxos.",
            "fluxo": {"id": dados["id"], "categoria": "", "titulo": dados["titulo"], "descricao": dados["descricao"],
                      "palavras": dados["palavras"], "exemplos": dados["exemplos"], "resposta": dados["resposta"]}}


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m helpjira.ferramentas.rascunho_fluxo", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("descricao")
    a = p.parse_args(argv)
    r = rascunhar(a.descricao)
    caminho = gravar_revisao(f"rascunho_{r['fluxo']['id']}", r)
    print(f"Rascunho gravado em {caminho} (revise antes de colar no arquivo de fluxos).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
