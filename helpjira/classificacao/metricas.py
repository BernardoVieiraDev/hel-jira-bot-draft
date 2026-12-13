"""
Métricas da avaliação (sem dependências): usadas pelo ajuste (validação) e pelo benchmark (teste).

Cada item avaliado vira um "registro" com: tipo, esperados (lista; [] = fora do escopo),
previsto (id ou None), candidatos (ids, do maior para o menor), usou_llm e ms.

- acurácia e F1-macro: só mensagens dentro do escopo com um assunto (não "multi");
  "Nenhuma das opções" conta como erro;
- top-3: o esperado está entre os 3 primeiros candidatos;
- FAR (aceitação indevida): fora do escopo classificado como algum tópico;
- FRR (rejeição indevida): dentro do escopo respondido como "Nenhuma das opções";
- disparo errado: classificado num tópico COM automação que não é (um d)o esperado —
  sobre todas as mensagens (dentro, fora e multi);
- multi: % em que os dois esperados estão no top-3; acerto = previsto é um dos esperados.
"""
import random
from collections import Counter, defaultdict

NENHUMA = "Nenhuma das opções"


def registro(item, resultado):
    esperados = list(item["esperados"]) if "esperados" in item else (
        [] if item.get("esperado") is None else [item["esperado"]])
    return {
        "texto": item["texto"], "tipo": item["tipo"], "esperados": esperados,
        "previsto": resultado.flow_id, "confianca": resultado.confianca,
        "candidatos": [c for c, _ in resultado.candidatos], "usou_llm": resultado.usou_llm,
        "ms": resultado.ms, "zona": getattr(resultado, "zona", ""), "detalhe": resultado.detalhe,
        "etapa": resultado.etapa,
    }


def _unicos(regs):
    return [r for r in regs if r["tipo"] not in ("fora_escopo", "multi")]


def f1_macro(regs):
    unicos = _unicos(regs)
    classes = sorted({r["esperados"][0] for r in unicos})
    if not classes:
        return 0.0
    tp, fp, fn = Counter(), Counter(), Counter()
    for r in unicos:
        verdadeiro, previsto = r["esperados"][0], r["previsto"]
        if previsto == verdadeiro:
            tp[verdadeiro] += 1
        else:
            fn[verdadeiro] += 1
            if previsto is not None:
                fp[previsto] += 1
    soma = 0.0
    for c in classes:
        p = tp[c] / (tp[c] + fp[c]) if tp[c] + fp[c] else 0.0
        rcl = tp[c] / (tp[c] + fn[c]) if tp[c] + fn[c] else 0.0
        soma += 2 * p * rcl / (p + rcl) if p + rcl else 0.0
    return soma / len(classes)


def far(regs):
    fora = [r for r in regs if r["tipo"] == "fora_escopo"]
    return sum(r["previsto"] is not None for r in fora) / len(fora) if fora else 0.0


def disparo_errado(regs, automacoes):
    if not regs:
        return 0.0
    return sum(r["previsto"] in automacoes and r["previsto"] not in r["esperados"] for r in regs) / len(regs)


def _percentil(valores, p):
    if not valores:
        return 0.0
    v = sorted(valores)
    k = (len(v) - 1) * p / 100
    i = int(k)
    return v[i] if i + 1 >= len(v) else v[i] + (v[i + 1] - v[i]) * (k - i)


def calcular(regs, automacoes, bootstrap=0, semente=42):
    """Todas as métricas de um método (dict). bootstrap>0 acrescenta IC 95% de F1 e FAR."""
    unicos = _unicos(regs)
    multi = [r for r in regs if r["tipo"] == "multi"]
    m = {
        "n": len(regs), "n_escopo": len(unicos),
        "acuracia": sum(r["previsto"] == r["esperados"][0] for r in unicos) / len(unicos) if unicos else 0.0,
        "f1_macro": f1_macro(regs),
        "top3": sum(r["esperados"][0] in r["candidatos"][:3] for r in unicos) / len(unicos) if unicos else 0.0,
        "far": far(regs),
        "frr": sum(r["previsto"] is None for r in unicos) / len(unicos) if unicos else 0.0,
        "disparo_errado": disparo_errado(regs, automacoes),
        "disparos_errados": sum(r["previsto"] in automacoes and r["previsto"] not in r["esperados"] for r in regs),
        "multi_top3": sum(all(e in r["candidatos"][:3] for e in r["esperados"]) for r in multi) / len(multi) if multi else 0.0,
        "multi_acerto": sum(r["previsto"] in r["esperados"] for r in multi) / len(multi) if multi else 0.0,
        "ms_p50": _percentil([r["ms"] for r in regs], 50),
        "ms_p95": _percentil([r["ms"] for r in regs], 95),
        "pct_llm": sum(r["usou_llm"] for r in regs) / len(regs) if regs else 0.0,
    }
    por_tipo = defaultdict(list)
    for r in regs:
        if r["tipo"] == "fora_escopo":
            por_tipo[r["tipo"]].append(r["previsto"] is None)
        elif r["tipo"] == "multi":
            por_tipo[r["tipo"]].append(r["previsto"] in r["esperados"])
        else:
            por_tipo[r["tipo"]].append(r["previsto"] == r["esperados"][0])
    m["por_tipo"] = {t: sum(v) / len(v) for t, v in sorted(por_tipo.items())}
    pares = Counter((r["esperados"][0], r["previsto"]) for r in unicos
                    if r["previsto"] is not None and r["previsto"] != r["esperados"][0])
    m["confusoes"] = [[a, b, n] for (a, b), n in pares.most_common(10)]
    if bootstrap:
        rng = random.Random(semente)
        f1s, fars = [], []
        for _ in range(bootstrap):
            amostra = [regs[rng.randrange(len(regs))] for _ in regs]
            f1s.append(f1_macro(amostra))
            fars.append(far(amostra))
        m["f1_ic95"] = [_percentil(f1s, 2.5), _percentil(f1s, 97.5)]
        m["far_ic95"] = [_percentil(fars, 2.5), _percentil(fars, 97.5)]
    return m


# Restrições do plano (seção 5.3), usadas no ajuste (validação) e na escolha (teste).
MAX_FAR = 0.05
MAX_DISPARO = 0.01


def atende_restricoes(m):
    return m["far"] <= MAX_FAR and m["disparo_errado"] <= MAX_DISPARO
