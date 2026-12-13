"""
Ajuste de hiperparâmetros e limiares — NUNCA usa o conjunto de teste.

1. Hiperparâmetros: validação cruzada estratificada de 5 dobras SÓ no treino (amostras dos
   fluxos), otimizando F1-macro (sem rejeição).
2. Limiares de rejeição (tau, sigma, minimo; tau_alto/tau_baixo do híbrido): escolhidos no
   conjunto de VALIDAÇÃO, maximizando F1-macro com as restrições FAR <= 5% e disparo errado
   <= 1%. Híbrido: grade de w e da fusão; LLM em no máximo 15% das mensagens.
   Sem conjunto de validação (caso do fluxos.json antigo): limiar = percentil 10 da confiança
   fora-da-dobra dos acertos no treino (não controla FAR; está indicado no relatório).
   Híbrido: os pesos do combinador vêm de validação cruzada no treino + as frases fora do
   escopo de dados/treino/fora_escopo.jsonl (que NÃO são de validação nem de teste).
3. Grava em config/classificacao.json, na chave do arquivo de fluxos.

Uso:
    python -m helpjira.classificacao.ajuste --fluxos config/fluxos_itsm.json \
        --validacao dados/avaliacao/itsm_validacao.jsonl
    python -m helpjira.classificacao.ajuste --fluxos config/fluxos.json
"""
import argparse
import json
import os
import sys
import time
from collections import defaultdict

from helpjira import config
from helpjira.classificacao import metricas
from helpjira.classificacao.preprocessamento import VISOES, amostras_de_treino
from helpjira.classificacao.registro import criar
from helpjira.fluxos import carregar_fluxos
from helpjira.parametros import automacao_do_fluxo

GRADES = {
    "tfidf_logreg": [{"C": c, "visoes": v} for c in (0.5, 1, 2, 5, 10) for v in VISOES],
    "tfidf_svm": [{"C": c, "visoes": v} for c in (0.1, 0.5, 1, 2) for v in VISOES],
    "bm25": [{"k1": k1, "b": b, "agregacao": a} for k1 in (1.2, 1.5, 2.0) for b in (0.5, 0.75, 0.9)
             for a in ("max", "soma_top3")],
    "knn": [{"k": k, "visoes": v} for k in (1, 3, 5, 7) for v in VISOES],
}
MAX_LLM = 0.15


def automacoes_de(fluxos):
    return {f["id"] for f in fluxos if automacao_do_fluxo(f)}


def _pseudo_fluxos(textos, rotulos):
    grupos = defaultdict(list)
    for t, r in zip(textos, rotulos):
        grupos[r].append(t)
    return [{"id": c, "titulo": "", "palavras": [], "exemplos": ex, "resposta": ""} for c, ex in grupos.items()]


def _dobras(rotulos, k=5):
    from sklearn.model_selection import StratifiedKFold

    return list(StratifiedKFold(n_splits=k, shuffle=True, random_state=42).split(rotulos, rotulos))


def _uma_dobra(nome, params, textos, rotulos, treino, teste):
    import warnings

    warnings.filterwarnings("ignore")
    m = criar(nome, **params)
    m.treinar(_pseudo_fluxos([textos[i] for i in treino], [rotulos[i] for i in treino]))
    regs, oof = [], []
    for i in teste:
        p = m.pontuar(textos[i])
        r = m.decidir(p)
        regs.append({"tipo": "parafrase", "esperados": [rotulos[i]], "previsto": r.flow_id})
        oof.append(({k: v for k, v in p.items() if isinstance(v, (int, float))}, r.flow_id == rotulos[i]))
    return metricas.f1_macro(regs), oof


def validacao_cruzada(nome, params, textos, rotulos, dobras, devolver_oof=False):
    """F1-macro médio das dobras (sem rejeição; dobras em paralelo). Com devolver_oof, também
    (números da pontuação, acertou) de cada amostra fora-da-dobra."""
    from joblib import Parallel, delayed

    partes = Parallel(n_jobs=-1)(delayed(_uma_dobra)(nome, params, textos, rotulos, tr, te) for tr, te in dobras)
    media = sum(f for f, _ in partes) / len(partes)
    oof = [o for _, lista in partes for o in lista]
    return (media, oof) if devolver_oof else media


def _avaliar_limiares(modelo, itens, pontos, automacoes, limiares):
    regs = [metricas.registro(item, modelo.decidir(p, **limiares)) for item, p in zip(itens, pontos)]
    return metricas.calcular(regs, automacoes)


def _melhor(candidatos):
    """candidatos: [(limiares, metricas)]. Maior F1 entre os que atendem às restrições."""
    validos = [c for c in candidatos if metricas.atende_restricoes(c[1])]
    if validos:
        return max(validos, key=lambda c: (round(c[1]["f1_macro"], 6), -c[1]["far"])), True
    return min(candidatos, key=lambda c: (c[1]["disparo_errado"], c[1]["far"], -c[1]["f1_macro"])), False


def _grade(valores, n=40):
    """Até n+1 valores distintos (quantis) de uma lista, mais o 0."""
    v = sorted(set(round(x, 4) for x in valores))
    if len(v) > n:
        v = [v[round(i * (len(v) - 1) / n)] for i in range(n + 1)]
    return sorted(set([0.0] + v))


def _grade_limiares(nome, pontos):
    if nome in ("tfidf_logreg", "tfidf_svm"):
        return [{"tau": t} for t in _grade([p["confianca"] for p in pontos], 80)]
    if nome == "knn":
        return [{"sigma": s} for s in _grade([p["sim_vizinho"] for p in pontos], 80)]
    if nome == "bm25":
        return [{"tau": t, "minimo": mn} for t in _grade([p["confianca"] for p in pontos], 20)
                for mn in _grade([p["top1"] for p in pontos], 20)]
    raise ValueError(nome)


def _tau_cinza_bm25(fluxos, params, itens):
    """O menor tau_cinza que manda no máximo 15% das mensagens da validação para o LLM."""
    m = criar("bm25", **params)
    m.treinar(fluxos)
    rejeitadas = []
    for item in itens:
        p = m.pontuar(item["texto"])
        if m.decidir(p).flow_id is None and p["top1"] > 0:
            rejeitadas.append(p["confianca"])
    rejeitadas.sort(reverse=True)
    limite = int(MAX_LLM * len(itens))
    if not rejeitadas or limite == 0:
        return {"tau_cinza": None, "usar_llm": True, "_cinza": 0.0}
    corte = rejeitadas[min(limite, len(rejeitadas)) - 1]
    cinza = sum(c >= corte for c in rejeitadas) / len(itens)
    while cinza > MAX_LLM:  # empates no corte
        corte += 1e-4
        cinza = sum(c >= corte for c in rejeitadas) / len(itens)
    return {"tau_cinza": round(corte, 4), "usar_llm": True, "_cinza": round(cinza, 4)}


def _limiar_sem_validacao(nome, oof):
    """Percentil 10 da confiança fora-da-dobra dos acertos (quando não há conjunto de validação)."""
    chave = {"tfidf_logreg": ("tau", "confianca"), "tfidf_svm": ("tau", "confianca"),
             "knn": ("sigma", "sim_vizinho"), "bm25": ("tau", "confianca")}[nome]
    valores = sorted(p[chave[1]] for p, ok in oof if ok)
    return {chave[0]: round(metricas._percentil(valores, 10), 4)} if valores else {}


def ajustar(caminho_fluxos, caminho_validacao=None, saida=print, cliente_llm=None, metodos=None, anteriores=None,
            negativos=None):
    """
    Devolve o dict de parâmetros ajustados para este arquivo de fluxos.
    metodos: subconjunto de GRADES e/ou "hibrido" (padrão: todos); os demais vêm de `anteriores`.
    """
    metodos = list(metodos or list(GRADES) + ["hibrido"])
    from helpjira.classificacao.avaliar import ler_jsonl

    fluxos = carregar_fluxos(caminho_fluxos)
    automacoes = automacoes_de(fluxos)
    textos, rotulos = amostras_de_treino(fluxos)
    dobras = _dobras(rotulos)
    itens = ler_jsonl(caminho_validacao) if caminho_validacao else []
    resultado = dict(anteriores or {})

    for nome, grade in GRADES.items():
        if nome not in metodos:
            continue
        inicio = time.perf_counter()
        notas = []
        for params in grade:
            notas.append((validacao_cruzada(nome, params, textos, rotulos, dobras), params))
            saida(f"  {nome} {params}: F1-CV={notas[-1][0]:.3f}")
        f1_cv, melhores = max(notas, key=lambda x: x[0])
        info = {"cv_f1": round(f1_cv, 4), "segundos": round(time.perf_counter() - inicio, 1)}

        variantes = [dict(melhores)]
        if nome == "tfidf_svm":
            variantes = [dict(melhores, calibrado=False), dict(melhores, calibrado=True)]
        escolhido = None
        for params in variantes:
            modelo = criar(nome, **params)
            modelo.treinar(fluxos)
            if itens:
                pontos = [modelo.pontuar(i["texto"]) for i in itens]
                cands = [(lim, _avaliar_limiares(modelo, itens, pontos, automacoes, lim))
                         for lim in _grade_limiares(nome, pontos)]
                (lim, m), ok = _melhor(cands)
                atual = (m["f1_macro"], dict(params, **lim), {"val_f1": round(m["f1_macro"], 4),
                         "val_far": round(m["far"], 4), "val_frr": round(m["frr"], 4),
                         "val_disparo": round(m["disparo_errado"], 4), "restricoes_ok": ok})
            else:
                _, oof = validacao_cruzada(nome, params, textos, rotulos, dobras, devolver_oof=True)
                atual = (0.0, dict(params, **_limiar_sem_validacao(nome, oof)),
                         {"limiar": "percentil 10 da confiança fora-da-dobra (sem validação)"})
            if escolhido is None or atual[0] > escolhido[0]:
                escolhido = atual
        _, params, extra = escolhido
        if nome == "bm25" and itens:  # zona cinzenta para o LLM: rejeitadas mais perto do limiar
            params = dict(params, **_tau_cinza_bm25(fluxos, params, itens))
            extra["val_zona_cinzenta"] = params.pop("_cinza")
        resultado[nome] = dict(params, _ajuste={**info, **extra})
        saida(f"=> {nome}: {params} {extra}")

    if "hibrido" in metodos:
        resultado["hibrido"] = ajustar_hibrido(fluxos, resultado, itens, automacoes, negativos or [], saida)
    return resultado


def _meta_dobra(params, textos, rotulos, treino, teste, negativos, exemplos):
    """Características fora-da-dobra para o combinador do híbrido (uma dobra). Só os EXEMPLOS
    (frases parecidas com mensagens reais) viram linhas de treino do combinador; palavras-chave,
    títulos e descrições ficam só no treino dos três modelos."""
    import warnings

    from helpjira.classificacao.hibrido import caracteristicas

    warnings.filterwarnings("ignore")
    h = criar("hibrido", usar_llm=False, **params)
    h.treinar(_pseudo_fluxos([textos[i] for i in treino], [rotulos[i] for i in treino]))
    X, y, amostras = [], [], []
    for texto, verdade in [(textos[i], rotulos[i]) for i in teste if textos[i] in exemplos] + [(t, None) for t in negativos]:
        base = h.saidas_base(texto)
        linhas = [(c, caracteristicas(base, c)) for c in base["candidatos"]]
        amostras.append((verdade, [(c, x) for c, x in linhas]))
        for c, x in linhas:
            X.append(x)
            y.append(int(c == verdade))
    return X, y, amostras


PESOS_NEGATIVOS = (1.0, 3.0, 6.0, 10.0, 20.0)  # peso das frases fora do escopo no treino do combinador


def treinar_combinador(fluxos, resultado, negativos, saida, peso_negativos=None):
    """
    Aprende os pesos do combinador do híbrido: validação cruzada de 5 dobras no treino (as
    saídas dos três modelos vêm sempre de modelos que NÃO viram a amostra) + frases fora do
    escopo de dados/treino/ (todas com rótulo 0). Devolve (pesos, informações).
    """
    from joblib import Parallel, delayed

    from helpjira.classificacao.hibrido import CARACTERISTICAS
    from helpjira.classificacao.preprocessamento import regressao_logistica

    textos, rotulos = amostras_de_treino(fluxos)
    dobras = _dobras(rotulos)
    params = {chave: {k: v for k, v in resultado.get(m, {}).items() if not k.startswith("_")}
              for chave, m in (("params_bm25", "bm25"), ("params_lr", "tfidf_logreg"), ("params_svm", "tfidf_svm"))}
    partes = [negativos[i::len(dobras)] for i in range(len(dobras))]
    exemplos = {e for f in fluxos for e in f["exemplos"]}
    blocos = treinar_combinador.cache.get(id(fluxos)) if hasattr(treinar_combinador, "cache") else None
    if blocos is None:
        blocos = Parallel(n_jobs=-1)(delayed(_meta_dobra)(params, textos, rotulos, tr, te, partes[k], exemplos)
                                     for k, (tr, te) in enumerate(dobras))
        treinar_combinador.cache = {id(fluxos): blocos}
    X, y, pesos_linha = [], [], []
    for b in blocos:
        for (verdade, linhas) in b[2]:
            for c, x in linhas:
                X.append(x)
                y.append(int(c == verdade))
                pesos_linha.append(1.0 if verdade is not None else (peso_negativos or 1.0))
    meta = regressao_logistica(1.0, max_iter=5000, random_state=42).fit(X, y, sample_weight=pesos_linha)
    pesos = {c: round(float(w), 5) for c, w in zip(CARACTERISTICAS, meta.coef_[0])}
    pesos["_intercepto"] = round(float(meta.intercept_[0]), 5)
    # Diagnóstico fora-da-dobra (o combinador em si foi treinado nesses dados: só referência).
    acertos = n = 0
    for _, _, amostras in blocos:
        for verdade, linhas in amostras:
            if verdade is None or not linhas:
                continue
            n += 1
            notas = meta.predict_proba([x for _, x in linhas])[:, 1]
            acertos += linhas[max(range(len(linhas)), key=lambda i: notas[i])][0] == verdade
    info = {"amostras_cv": n, "negativos": len(negativos), "peso_negativos": peso_negativos or 1.0,
            "linhas": len(X), "acerto_top1_cv": round(acertos / n, 4) if n else 0.0}
    saida(f"  combinador: {info}")
    saida(f"  pesos: {pesos}")
    return params, pesos, info


def ajustar_hibrido(fluxos, resultado, itens, automacoes, negativos, saida):
    """Combinador (CV no treino; o peso das frases fora do escopo é escolhido na validação) +
    limiares na validação: tau_alto (F1 com restrições) e tau_baixo (o menor que mantém a zona
    cinzenta — chamadas ao LLM — em <= 15%)."""
    if hasattr(treinar_combinador, "cache"):
        del treinar_combinador.cache
    if not itens:  # sem validação (fluxos antigo)
        params, pesos, info = treinar_combinador(fluxos, resultado, negativos, saida, PESOS_NEGATIVOS[1])
        return dict(pesos=pesos, tau_alto=0.5, tau_baixo=0.3, usar_llm=True,
                    _ajuste={**info, "limiar": "sem validação: tau_alto 0,5 e tau_baixo 0,3 (padrão)"})
    melhor = None
    for peso_neg in PESOS_NEGATIVOS:
        params, pesos, info = treinar_combinador(fluxos, resultado, negativos, saida, peso_neg)
        h = criar("hibrido", usar_llm=False, pesos=pesos, **params)
        h.treinar(fluxos)
        pontos = [h.pontuar(i["texto"]) for i in itens]
        tops = [max(p["notas"].values(), default=0.0) for p in pontos]
        cands = [({"tau_alto": ta, "tau_baixo": ta, "usar_llm": False},
                  _avaliar_limiares(h, itens, pontos, automacoes, {"tau_alto": ta, "tau_baixo": ta, "usar_llm": False}))
                 for ta in _grade(tops, 80)]
        (lim, m), ok = _melhor(cands)
        saida(f"  peso_negativos={peso_neg}: tau_alto={lim['tau_alto']} F1={m['f1_macro']:.3f} FAR={m['far']:.3f} "
              f"FRR={m['frr']:.3f} disparo={m['disparo_errado']:.3f} ok={ok}")
        chave = (ok, round(m["f1_macro"], 6))
        if melhor is None or chave > melhor[0]:
            melhor = (chave, pesos, info, lim, m, ok, tops)
    _, pesos, info, lim, m, ok, tops = melhor
    tau_alto = lim["tau_alto"]
    tau_baixo = tau_alto
    for tb in sorted({round(t, 4) for t in tops if t <= tau_alto}):
        if sum(tb <= t < tau_alto for t in tops) / len(tops) <= MAX_LLM:
            tau_baixo = tb
            break
    cinza = sum(tau_baixo <= t < tau_alto for t in tops) / len(tops)
    val = {"val_f1": round(m["f1_macro"], 4), "val_far": round(m["far"], 4), "val_frr": round(m["frr"], 4),
           "val_disparo": round(m["disparo_errado"], 4), "val_zona_cinzenta": round(cinza, 4), "restricoes_ok": ok}
    saida(f"=> hibrido: peso_negativos={info['peso_negativos']} tau_alto={tau_alto} tau_baixo={tau_baixo} {val}")
    return dict(pesos=pesos, tau_alto=tau_alto, tau_baixo=tau_baixo, usar_llm=True, _ajuste={**info, **val})


def gravar(nome_arquivo_fluxos, parametros, caminho=None):
    caminho = caminho or config.ARQUIVO_CLASSIFICACAO
    dados = {}
    if os.path.isfile(caminho):
        with open(caminho, encoding="utf-8") as arq:
            dados = json.load(arq)
    dados[os.path.basename(nome_arquivo_fluxos)] = parametros
    with open(caminho, "w", encoding="utf-8") as arq:
        json.dump(dados, arq, ensure_ascii=False, indent=2)
        arq.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m helpjira.classificacao.ajuste", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fluxos", required=True)
    parser.add_argument("--validacao", help="conjunto de validação (.jsonl); NUNCA o de teste")
    parser.add_argument("--metodos", default=",".join(list(GRADES) + ["hibrido"]),
                        help="ajusta só estes (os demais ficam como estão no classificacao.json)")
    parser.add_argument("--negativos", default="dados/treino/fora_escopo.jsonl",
                        help="frases fora do escopo SÓ para treinar o combinador do híbrido")
    args = parser.parse_args(argv)
    if args.validacao and "teste" in os.path.basename(args.validacao):
        sys.exit("Erro: o ajuste não pode usar o conjunto de teste.")
    fluxos = config.caminho_do_projeto(args.fluxos)
    inicio = time.perf_counter()
    from helpjira.classificacao.registro import ler_parametros

    metodos = [m.strip() for m in args.metodos.split(",") if m.strip()]
    from helpjira.classificacao.avaliar import ler_jsonl

    caminho_neg = config.caminho_do_projeto(args.negativos)
    negativos = [i["texto"] for i in ler_jsonl(caminho_neg)] if os.path.isfile(caminho_neg) else []
    params = ajustar(fluxos, config.caminho_do_projeto(args.validacao) if args.validacao else None,
                     metodos=metodos, anteriores=ler_parametros(fluxos), negativos=negativos)
    gravar(fluxos, params)
    print(f"\nGravado em {config.ARQUIVO_CLASSIFICACAO} ({time.perf_counter() - inicio:.0f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
