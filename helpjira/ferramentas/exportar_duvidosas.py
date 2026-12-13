"""
Junta, do logs/bot.log, as mensagens com baixa confiança ou "Nenhuma das opções" num CSV
para rotular (base para crescer os exemplos e para um teste com mensagens reais).

    python -m helpjira.ferramentas.exportar_duvidosas --dias 7 [--limiar 0.5] [--pre-rotular-com-llm]

Entra no CSV: "Nenhuma das opções", zona cinzenta/baixa do híbrido, ou confiança abaixo do
limiar (estratégias novas). Com --pre-rotular-com-llm, o LLM sugere um tópico (coluna
rotulo_sugerido); a coluna rotulo_correto fica para o humano.
Grava em dados/revisao/duvidosas_<data>.csv.
"""
import argparse
import ast
import csv
import datetime
import glob
import os
import re
import sys

from helpjira import config
from helpjira.ferramentas._comum import PASTA_REVISAO, cliente_offline
from helpjira.fluxos import carregar_fluxos
from helpjira.llm import prompts

_RE_LINHA = re.compile(
    r"^(?P<data>\d{4}-\d{2}-\d{2} [\d:,]+) INFO \S+: canal=\S+ usuario=\S* "
    r"msg=(?P<msg>'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\") fluxo=(?P<fluxo>.+?) etapa=(?P<etapa>\S+) "
    r".*? nota=(?P<nota>[\d.]+)(?P<resto>.*)$")
_RE_CAMPO = {
    "metodo": re.compile(r" metodo=(\S+)"), "confianca": re.compile(r" confianca=([\d.]+)"),
    "zona": re.compile(r" zona=(\S+)"), "candidatos": re.compile(r" candidatos=(\[.*?\]) usou_llm="),
}
NENHUMA = "Nenhuma das opções"


def ler_log(arquivos, desde):
    """Mensagens classificadas no log a partir da data `desde` (lista de dicts)."""
    linhas = []
    for caminho in arquivos:
        with open(caminho, encoding="utf-8", errors="replace") as arq:
            for linha in arq:
                m = _RE_LINHA.match(linha.rstrip("\n"))
                if not m:
                    continue
                data = datetime.datetime.strptime(m["data"][:19], "%Y-%m-%d %H:%M:%S")
                if data < desde:
                    continue
                extra = {k: (r.search(m["resto"]).group(1) if r.search(m["resto"]) else "") for k, r in _RE_CAMPO.items()}
                linhas.append({
                    "data": m["data"][:19], "mensagem": ast.literal_eval(m["msg"]), "fluxo_previsto": m["fluxo"],
                    "metodo": extra["metodo"] or "atual",
                    "confianca": float(extra["confianca"] or m["nota"]), "zona": extra["zona"] if extra["zona"] != "-" else "",
                    "candidatos": extra["candidatos"],
                })
    return linhas


def duvidosa(r, limiar):
    if r["fluxo_previsto"] == NENHUMA or r["zona"] in ("cinzenta", "baixa"):
        return True
    return r["metodo"] != "atual" and r["confianca"] < limiar


def exportar(dias=7, limiar=0.5, pre_rotular=False, arquivos=None, cliente=None, agora=None):
    arquivos = arquivos or sorted(glob.glob(os.path.join(config.PASTA_LOGS, "bot.log*")))
    desde = (agora or datetime.datetime.now()) - datetime.timedelta(days=dias)
    vistas, linhas = set(), []
    for r in ler_log(arquivos, desde):
        if duvidosa(r, limiar) and r["mensagem"] not in vistas:
            vistas.add(r["mensagem"])
            linhas.append(r)
    if pre_rotular and linhas:
        c = cliente_offline(cliente)
        fluxos = carregar_fluxos(config.ARQUIVO_FLUXOS)
        ids = [f["id"] for f in fluxos]
        for r in linhas:
            d = c.json(prompts.SISTEMA_CLASSIFICAR, prompts.usuario_classificar(r["mensagem"], fluxos),
                       prompts.schema_classificar(ids), uso="pre_rotular")
            r["rotulo_sugerido"] = (d or {}).get("flow_id", "")
    os.makedirs(PASTA_REVISAO, exist_ok=True)
    caminho = os.path.join(PASTA_REVISAO, f"duvidosas_{datetime.date.today().isoformat()}.csv")
    campos = ["data", "mensagem", "fluxo_previsto", "confianca", "metodo", "zona", "candidatos",
              "rotulo_sugerido", "rotulo_correto"]
    with open(caminho, "w", encoding="utf-8-sig", newline="") as arq:
        w = csv.DictWriter(arq, fieldnames=campos, extrasaction="ignore")
        w.writeheader()
        for r in linhas:
            w.writerow({**r, "rotulo_sugerido": r.get("rotulo_sugerido", ""), "rotulo_correto": ""})
    return caminho, len(linhas)


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m helpjira.ferramentas.exportar_duvidosas", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dias", type=int, default=7)
    p.add_argument("--limiar", type=float, default=0.5)
    p.add_argument("--pre-rotular-com-llm", action="store_true")
    a = p.parse_args(argv)
    caminho, n = exportar(a.dias, a.limiar, a.pre_rotular_com_llm)
    print(f"{n} mensagens exportadas para {caminho}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
