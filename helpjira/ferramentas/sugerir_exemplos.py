"""
Gera frases candidatas para um tópico com o LLM, para REVISÃO HUMANA.

    python -m helpjira.ferramentas.sugerir_exemplos --fluxo mudanca_emergencial --n 20 \
        [--fluxos config/fluxos_itsm.json]

Grava em dados/revisao/sugestoes_<id>_<data>.json. Descarta frases quase iguais (difflib
>= 0.85) aos exemplos atuais e aos conjuntos de avaliação (para não contaminar o teste).
Nunca escreve no fluxos_*.json: quem revisa copia as boas para "exemplos".
"""
import argparse
import sys

from helpjira import config
from helpjira.ferramentas._comum import cliente_offline, frases_de_avaliacao, gravar_revisao, parecida
from helpjira.fluxos import carregar_fluxos
from helpjira.llm import prompts
from helpjira.texto import normalizar


def sugerir(fluxos, fid, n=20, cliente=None):
    por_id = {f["id"]: f for f in fluxos}
    if fid not in por_id:
        raise SystemExit(f"Fluxo desconhecido: {fid}")
    fluxo = por_id[fid]
    vizinhos = [f for f in fluxos if f["id"] != fid and f.get("categoria") == fluxo.get("categoria")][:8]
    dados = cliente_offline(cliente).json(prompts.SISTEMA_SUGERIR_EXEMPLOS,
                                          prompts.usuario_sugerir_exemplos(fluxo, n, vizinhos),
                                          prompts.schema_sugerir_exemplos(n), uso="sugerir_exemplos")
    if not dados:
        raise SystemExit("O LLM não devolveu sugestões válidas.")
    existentes = [normalizar(e) for e in fluxo["exemplos"]]
    avaliacao = frases_de_avaliacao()
    aceitas, descartadas = [], []
    for frase in dados["exemplos"]:
        frase = " ".join(str(frase).split())
        if not frase:
            continue
        if parecida(frase, existentes):
            descartadas.append({"frase": frase, "motivo": "parecida com um exemplo atual"})
        elif parecida(frase, avaliacao):
            descartadas.append({"frase": frase, "motivo": "parecida com uma frase de teste/validação"})
        else:
            aceitas.append(frase)
            existentes.append(normalizar(frase))
    return {"fluxo": fid, "gerado_por_llm": True,
            "aviso": "Revise antes de usar. Não use em teste/validação.",
            "sugestoes": aceitas, "descartadas": descartadas}


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m helpjira.ferramentas.sugerir_exemplos", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--fluxo", required=True)
    p.add_argument("--n", type=int, default=20)
    p.add_argument("--fluxos", default=None)
    a = p.parse_args(argv)
    fluxos = carregar_fluxos(config.caminho_do_projeto(a.fluxos) if a.fluxos else config.ARQUIVO_FLUXOS)
    caminho = gravar_revisao(f"sugestoes_{a.fluxo}", sugerir(fluxos, a.fluxo, a.n))
    print(f"Sugestões gravadas em {caminho} (revise antes de copiar para o arquivo de fluxos).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
