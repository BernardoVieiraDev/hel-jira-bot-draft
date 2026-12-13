"""
Avaliação dos classificadores (benchmark) e verificação dos conjuntos de avaliação.

Benchmark (Fase 5) — o conjunto de TESTE é usado uma vez por método, no fim:
    python -m helpjira.classificacao.avaliar \
        --fluxos config/fluxos_itsm.json --dados dados/avaliacao/itsm_teste.jsonl \
        --metodos atual,tfidf_logreg,tfidf_svm,bm25,knn,hibrido,llm --saida docs/resultados/
Gera benchmark_AAAA-MM-DD[_sufixo].md (legível) e .json (números). Os parâmetros vêm de
config/classificacao.json (rode antes o ajuste: python -m helpjira.classificacao.ajuste).
"hibrido" avalia o híbrido sem LLM e "hibrido + LLM" (só se o Ollama responder);
"llm" e "hibrido + LLM" ficam "não avaliado" sem Ollama.

Verificar os dados (Fase 2 do plano):
    python -m helpjira.classificacao.avaliar --verificar-dados
    python -m helpjira.classificacao.avaliar --verificar-dados --fluxos config/fluxos_itsm.json \
        --dados dados/avaliacao/itsm_teste.jsonl

Sem --dados, verifica os três conjuntos padrão, cada um contra o seu arquivo de fluxos:
itsm_validacao/itsm_teste -> config/fluxos_itsm.json; legado_teste -> config/fluxos.json.
Também confere se validação e teste não repetem frases entre si.

Formato de cada linha (JSON Lines):
    {"texto": "...", "esperado": "<id>" | null, "tipo": "..."}
    {"texto": "...", "esperados": ["<id>", "<id>"], "tipo": "multi"}
"""
import argparse
import difflib
import json
import os
import sys
import time
from collections import Counter

from helpjira import config
from helpjira.classificacao import metricas
from helpjira.texto import normalizar

TIPOS = ("parafrase", "curta", "longa", "erro_digitacao", "com_card", "vizinho_confundivel", "fora_escopo", "multi")

# Uma frase de avaliação com similaridade >= este valor com algum exemplo de treino é "quase repetida".
LIMIAR_SOBREPOSICAO = 0.85
# Pelo menos esta fração das frases dentro do escopo não deve conter palavra-chave do tópico.
MIN_SEM_PALAVRA_CHAVE = 0.40
# Faixa aceitável para a fração de "vizinho_confundivel" no arquivo (alvo ~15%).
FAIXA_VIZINHO = (0.10, 0.20)

PADROES = (
    ("dados/avaliacao/itsm_validacao.jsonl", "config/fluxos_itsm.json"),
    ("dados/avaliacao/itsm_teste.jsonl", "config/fluxos_itsm.json"),
    ("dados/avaliacao/legado_teste.jsonl", "config/fluxos.json"),
    ("dados/avaliacao/itsm_teste2.jsonl", "config/fluxos_itsm.json"),
)


def ler_jsonl(caminho):
    """Lê um arquivo JSON Lines. Levanta ValueError com a linha do erro."""
    itens = []
    with open(caminho, encoding="utf-8") as arq:
        for n, linha in enumerate(arq, 1):
            if not linha.strip():
                continue
            try:
                itens.append(json.loads(linha))
            except json.JSONDecodeError as e:
                raise ValueError(f"{os.path.basename(caminho)} linha {n}: JSON inválido ({e.msg})")
    return itens


def esperados_do_item(item):
    """Lista de ids esperados ([] = fora do escopo)."""
    if "esperados" in item:
        return list(item["esperados"])
    return [] if item.get("esperado") is None else [item["esperado"]]


def _similar(a, b):
    sm = difflib.SequenceMatcher(None, a, b)
    if sm.real_quick_ratio() < LIMIAR_SOBREPOSICAO or sm.quick_ratio() < LIMIAR_SOBREPOSICAO:
        return 0.0
    return sm.ratio()


def mais_parecido(texto_norm, candidatos):
    """(nota, candidato) do texto mais parecido numa lista de textos normalizados."""
    melhor = (0.0, None)
    for c in candidatos:
        nota = _similar(texto_norm, c)
        if nota > melhor[0]:
            melhor = (nota, c)
    return melhor


def verificar_conjunto(caminho_dados, caminho_fluxos, saida=print):
    """
    Verifica um conjunto de avaliação contra um arquivo de fluxos.
    Devolve (lista_de_problemas, textos_normalizados) — problemas vazios = ok.
    """
    from helpjira.fluxos import carregar_fluxos

    problemas = []
    fluxos = carregar_fluxos(caminho_fluxos)
    ids = [f["id"] for f in fluxos]
    palavras = {f["id"]: [normalizar(p) for p in f["palavras"] if normalizar(p)] for f in fluxos}
    treino = [normalizar(e) for f in fluxos for e in f["exemplos"]]
    itens = ler_jsonl(caminho_dados)

    saida(f"\n== {os.path.relpath(caminho_dados, config.PASTA)}  (fluxos: {os.path.basename(caminho_fluxos)}, "
          f"{len(fluxos)} tópicos, {len(treino)} exemplos de treino)")

    # 1. Campos, tipos e ids válidos.
    tipos = Counter()
    for n, item in enumerate(itens, 1):
        texto, tipo = item.get("texto"), item.get("tipo")
        if not isinstance(texto, str) or not texto.strip():
            problemas.append(f"linha {n}: sem texto")
        if tipo not in TIPOS:
            problemas.append(f"linha {n}: tipo inválido ({tipo!r})")
        esperados = esperados_do_item(item)
        for e in esperados:
            if e not in ids:
                problemas.append(f"linha {n}: id desconhecido {e!r}")
        if tipo == "multi" and (len(esperados) != 2 or len(set(esperados)) != 2):
            problemas.append(f"linha {n}: 'multi' precisa de 2 ids diferentes em 'esperados'")
        if tipo == "fora_escopo" and esperados:
            problemas.append(f"linha {n}: 'fora_escopo' deve ter esperado null")
        if tipo not in ("fora_escopo", "multi") and len(esperados) != 1:
            problemas.append(f"linha {n}: tipo {tipo} precisa de um 'esperado'")
        tipos[tipo] += 1

    # 2. Contagens por tópico.
    por_topico = Counter(item["esperado"] for item in itens
                         if item.get("tipo") not in ("fora_escopo", "multi") and item.get("esperado"))
    sem_frase = [i for i in ids if por_topico[i] == 0]
    contagens = sorted(set(por_topico.values()))
    saida(f"Frases por tópico: {', '.join(map(str, contagens))} "
          f"({len(por_topico)} de {len(ids)} tópicos com frases)")
    if sem_frase:
        problemas.append(f"tópicos sem nenhuma frase: {', '.join(sem_frase)}")
    if len(contagens) > 1:
        desiguais = {i: por_topico[i] for i in ids if por_topico[i] != max(contagens)}
        problemas.append(f"contagens desiguais por tópico: {desiguais}")

    # 3. Duplicatas dentro do arquivo.
    normalizados = [normalizar(item.get("texto", "")) for item in itens]
    repetidos = [t for t, c in Counter(normalizados).items() if c > 1]
    for t in repetidos:
        problemas.append(f"frase repetida no arquivo: {t!r}")

    # 4. Sobreposição com o treino (difflib >= 0.85 com algum exemplo).
    sobrepostas = []
    for item, norm in zip(itens, normalizados):
        nota, exemplo = mais_parecido(norm, treino)
        if nota >= LIMIAR_SOBREPOSICAO:
            sobrepostas.append((nota, item["texto"], exemplo))
    for nota, texto, exemplo in sorted(sobrepostas, reverse=True):
        problemas.append(f"quase igual ao treino ({nota:.2f}): {texto!r} ~ {exemplo!r}")
    saida(f"Sobreposição com o treino (similaridade >= {LIMIAR_SOBREPOSICAO}): {len(sobrepostas)} frase(s)")

    # 5. Frases dentro do escopo sem nenhuma palavra-chave do tópico.
    dentro = [(item, norm) for item, norm in zip(itens, normalizados)
              if item.get("tipo") not in ("fora_escopo", "multi")]
    sem_chave = sum(1 for item, norm in dentro if not any(p in norm for p in palavras.get(item["esperado"], [])))
    frac = sem_chave / len(dentro) if dentro else 0.0
    saida(f"Dentro do escopo sem palavra-chave do tópico: {sem_chave}/{len(dentro)} ({frac:.0%}; mínimo {MIN_SEM_PALAVRA_CHAVE:.0%})")
    if frac < MIN_SEM_PALAVRA_CHAVE:
        problemas.append(f"só {frac:.0%} das frases sem palavra-chave (mínimo {MIN_SEM_PALAVRA_CHAVE:.0%})")

    # 6. Distribuição de tipos.
    total = len(itens)
    saida("Tipos: " + ", ".join(f"{t}={tipos[t]} ({tipos[t] / total:.0%})" for t in TIPOS if tipos[t]))
    frac_viz = tipos["vizinho_confundivel"] / total if total else 0.0
    if not FAIXA_VIZINHO[0] <= frac_viz <= FAIXA_VIZINHO[1]:
        problemas.append(f"vizinho_confundivel em {frac_viz:.0%} das frases (alvo ~15%)")
    saida(f"Total: {total} frases | {'OK' if not problemas else f'{len(problemas)} problema(s)'}")
    return problemas, normalizados


def verificar_dados(pares=None, saida=print):
    """Verifica os pares (dados, fluxos). Devolve a lista de todos os problemas encontrados."""
    pares = pares or [(config.caminho_do_projeto(d), config.caminho_do_projeto(f)) for d, f in PADROES]
    todos, textos_por_arquivo = [], {}
    for dados, fluxos in pares:
        problemas, normalizados = verificar_conjunto(dados, fluxos, saida)
        todos += [f"{os.path.basename(dados)}: {p}" for p in problemas]
        textos_por_arquivo[dados] = normalizados

    # Validação x teste: nenhuma frase igual ou quase igual entre os dois.
    val = config.caminho_do_projeto(PADROES[0][0])
    tst = config.caminho_do_projeto(PADROES[1][0])
    if val in textos_por_arquivo and tst in textos_por_arquivo:
        cruzadas = 0
        for t in textos_por_arquivo[tst]:
            nota, outro = mais_parecido(t, textos_por_arquivo[val])
            if nota >= LIMIAR_SOBREPOSICAO:
                cruzadas += 1
                todos.append(f"teste x validação ({nota:.2f}): {t!r} ~ {outro!r}")
        saida(f"\n== validação x teste: {cruzadas} frase(s) quase iguais")

    saida("\n" + ("VERIFICAÇÃO OK" if not todos else f"VERIFICAÇÃO FALHOU: {len(todos)} problema(s)"))
    for p in todos:
        saida("  - " + p)
    return todos


# ---------------------------------------------------------------------------
# Benchmark
# ---------------------------------------------------------------------------
METODOS_PADRAO = "atual,tfidf_logreg,tfidf_svm,bm25,knn,hibrido,llm"
EXPLICAVEIS = {"atual", "bm25", "knn", "hibrido"}  # mostram a palavra ou o exemplo parecido


def _sem_ajuste(params):
    return {k: v for k, v in params.items() if not k.startswith("_")}


def _modelos(metodos, todos, cliente):
    """[(rótulo, nome_base, modelo ou None se não avaliado, motivo)]"""
    from helpjira.classificacao.registro import criar, parametros_para

    lista = []
    for nome in metodos:
        if nome == "atual":
            lista.append(("atual", "atual", criar("atual", candidatos=True), ""))
        elif nome == "llm":
            if cliente is None:
                lista.append(("llm", "llm", None, "Ollama indisponível"))
            else:
                lista.append(("llm", "llm", criar("llm", cliente=cliente), ""))
        elif nome == "hibrido":
            final = parametros_para("hibrido", todos)
            lista.append(("hibrido", "hibrido", criar("hibrido", **dict(final, usar_llm=False)), ""))
            if cliente is None:
                lista.append(("hibrido + LLM", "hibrido", None, "Ollama indisponível"))
            else:
                lista.append(("hibrido + LLM", "hibrido", criar("hibrido", cliente=cliente, **dict(final, usar_llm=True)), ""))
        elif nome == "bm25":
            params = parametros_para("bm25", todos)
            lista.append(("bm25", "bm25", criar("bm25", **dict(params, usar_llm=False)), ""))
            if params.get("tau_cinza") is not None:
                if cliente is None:
                    lista.append(("bm25 + LLM", "bm25", None, "Ollama indisponível"))
                else:
                    lista.append(("bm25 + LLM", "bm25", criar("bm25", cliente=cliente, **dict(params, usar_llm=True)), ""))
        else:
            lista.append((nome, nome, criar(nome, **parametros_para(nome, todos)), ""))
    return lista


def escolher(resultados):
    """Critério 5.3 (definido antes de olhar o teste). Devolve (rótulo vencedor, explicação)."""
    elegiveis = {r: m for r, m in resultados.items() if m and r != "atual" and not m.get("llm_invalido")}
    aprovados = {r: m for r, m in elegiveis.items() if metricas.atende_restricoes(m)}
    eliminados = sorted(set(elegiveis) - set(aprovados))
    if not aprovados:
        return None, f"nenhum método atende às restrições (eliminados: {', '.join(eliminados)})"
    melhor = max(aprovados, key=lambda r: aprovados[r]["f1_macro"])
    lo = aprovados[melhor]["f1_ic95"][0]
    empatados = [r for r, m in aprovados.items() if m["f1_ic95"][1] >= lo]
    vencedor = min(empatados, key=lambda r: (aprovados[r]["pct_llm"], aprovados[r]["ms_p95"],
                                             r.split()[0] not in EXPLICAVEIS))
    texto = (f"Eliminados por FAR > 5% ou disparo errado > 1%: {', '.join(eliminados) or 'nenhum'}. "
             f"Maior F1-macro: {melhor} ({aprovados[melhor]['f1_macro']:.3f}). "
             f"Empatados estatisticamente com ele (IC 95% se sobrepõem): {', '.join(sorted(empatados))}. "
             f"Desempate: menos LLM, depois menor latência p95, depois mais explicável -> {vencedor}.")
    return vencedor, texto


def _pct(x):
    return f"{100 * x:.1f}%"


def _ic(par, pct=False):
    return f"[{_pct(par[0])}–{_pct(par[1])}]" if pct else f"[{par[0]:.3f}–{par[1]:.3f}]"


def relatorio_md(info, resultados, nao_avaliados, vencedor, explicacao, erros_vencedor):
    linhas = [f"# Benchmark de classificadores — {info['data']}", "",
              f"- Fluxos: `{info['fluxos']}` ({info['n_fluxos']} tópicos, {info['n_treino']} amostras de treino)",
              f"- Teste: `{info['dados']}` ({info['n_itens']} mensagens: {info['n_escopo']} dentro do escopo, "
              f"{info['n_fora']} fora do escopo, {info['n_multi']} com dois pedidos)",
              f"- Parâmetros: `config/classificacao.json` (ajustados só com treino e validação)",
              f"- Automações (para \"disparo errado\"): {', '.join(sorted(info['automacoes'])) or 'nenhuma'}",
              f"- Intervalos: bootstrap com 1000 reamostragens (IC 95%). Máquina: {info['maquina']}", "",
              "## Tabela comparativa", "",
              "| Método | F1-macro [IC 95%] | Acurácia | Top-3 | FAR [IC 95%] | FRR | Disparo errado | "
              "Multi (2 no top-3) | p50 / p95 (ms) | Treino (s) | % LLM |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r, m in resultados.items():
        marca = " **(vencedor)**" if r == vencedor else (" (referência)" if r == "atual" else "")
        if m.get("llm_invalido"):
            marca += f" ⚠ LLM falhou em {m['llm_falhas']}/{m['llm_chamadas']} chamadas"
        linhas.append(
            f"| {r}{marca} | {m['f1_macro']:.3f} {_ic(m['f1_ic95'])} | {_pct(m['acuracia'])} | {_pct(m['top3'])} | "
            f"{_pct(m['far'])} {_ic(m['far_ic95'], True)} | {_pct(m['frr'])} | "
            f"{_pct(m['disparo_errado'])} ({m['disparos_errados']}) | {_pct(m['multi_top3'])} | "
            f"{m['ms_p50']:.1f} / {m['ms_p95']:.1f} | {m['treino_s']:.2f} | {_pct(m['pct_llm'])} |")
    for r, motivo in nao_avaliados.items():
        linhas.append(f"| {r} | não avaliado ({motivo}) | | | | | | | | | |")
    tipos = sorted({t for m in resultados.values() for t in m["por_tipo"]})
    linhas += ["", "## Acerto por tipo de mensagem", "",
               "fora_escopo = respondeu \"Nenhuma das opções\"; multi = escolheu um dos dois assuntos.", "",
               "| Método | " + " | ".join(tipos) + " |", "|---|" + "---|" * len(tipos)]
    for r, m in resultados.items():
        linhas.append(f"| {r} | " + " | ".join(_pct(m["por_tipo"].get(t, 0.0)) for t in tipos) + " |")
    if info.get("llm"):
        linhas += ["", "## Uso do LLM", "", f"Modelo `{info['llm']['modelo']}` em `{info['llm']['host']}`, "
                   f"timeout {info['llm']['timeout']:.0f} s.", "", "| Uso | Chamadas | OK | Falhas | Cache | Tempo médio |",
                   "|---|---|---|---|---|---|"]
        for uso, e in info["llm"]["estatisticas"].items():
            feitas = e["ok"] + e["falhas"]
            linhas.append(f"| {uso} | {e['chamadas']} | {e['ok']} | {e['falhas']} | {e['cache']} | "
                          f"{(e['ms'] / feitas if feitas else 0) / 1000:.1f} s |")
    linhas += ["", "## Escolha (critério 5.3)", "", explicacao, ""]
    if vencedor:
        m = resultados[vencedor]
        linhas += [f"## Pares mais confundidos — {vencedor}", "", "| Esperado | Previsto | Vezes |", "|---|---|---|"]
        linhas += [f"| {a} | {b} | {n} |" for a, b, n in m["confusoes"]] or ["| — | — | — |"]
        linhas += ["", f"## Erros do vencedor ({vencedor}) — amostra de 10", "",
                   "| Mensagem | Tipo | Esperado | Previsto | Top-3 |", "|---|---|---|---|---|"]
        for e in erros_vencedor:
            linhas.append(f"| {e['texto']} | {e['tipo']} | {', '.join(e['esperados']) or 'nenhum'} | "
                          f"{e['previsto'] or metricas.NENHUMA} | {', '.join(e['candidatos'][:3])} |")
    linhas += ["", "## Pares mais confundidos — todos os métodos", ""]
    for r, m in resultados.items():
        pares = "; ".join(f"{a}→{b} ({n})" for a, b, n in m["confusoes"][:5]) or "—"
        linhas.append(f"- **{r}**: {pares}")
    return "\n".join(linhas) + "\n"


def benchmark(caminho_fluxos, caminho_dados, metodos, pasta_saida, sufixo="", saida=print, llm_timeout=60):
    import datetime
    import platform
    import random

    from helpjira.classificacao.ajuste import automacoes_de
    from helpjira.classificacao.preprocessamento import amostras_de_treino
    from helpjira.classificacao.registro import ler_parametros
    from helpjira.fluxos import carregar_fluxos
    from helpjira.llm.cliente import ClienteLLM

    fluxos = carregar_fluxos(caminho_fluxos)
    itens = ler_jsonl(caminho_dados)
    automacoes = automacoes_de(fluxos)
    todos = ler_parametros(caminho_fluxos)
    cliente = None
    if any(m in ("llm", "hibrido", "bm25") for m in metodos):
        try:
            c = ClienteLLM(timeout=llm_timeout)
            cliente = c if c.verificar_conexao() else None
        except Exception:
            cliente = None
        if cliente is not None:
            cliente.falhas_para_desligar = None  # no benchmark, cada falha conta (nada de desligar)
            saida(f"Carregando o modelo {cliente.modelo} (a primeira chamada é a mais lenta)...")
            ms = cliente.aquecer()
            if ms is None:
                saida("O modelo não respondeu no aquecimento; as versões com LLM não serão avaliadas.")
                cliente = None
            else:
                saida(f"Modelo pronto em {ms / 1000:.1f} s.")
        saida(f"Ollama: {'disponível (' + cliente.host + ', ' + cliente.modelo + ')' if cliente else 'indisponível (as versões com LLM não serão avaliadas)'}")

    resultados, nao_avaliados, registros = {}, {}, {}
    for rotulo, _, modelo, motivo in _modelos(metodos, todos, cliente):
        if modelo is None:
            nao_avaliados[rotulo] = motivo
            continue
        inicio = time.perf_counter()
        modelo.treinar(fluxos)
        treino = time.perf_counter() - inicio
        regs = []
        for n_item, item in enumerate(itens, 1):
            regs.append(metricas.registro(item, modelo.classificar(item["texto"])))
            if getattr(modelo, "cliente", None) is not None and n_item % 25 == 0:
                saida(f"  {rotulo}: {n_item}/{len(itens)} mensagens...")
        m = metricas.calcular(regs, automacoes, bootstrap=1000)
        m["treino_s"] = treino
        if getattr(modelo, "cliente", None) is not None:
            usos = [r for r in regs if r["usou_llm"]]
            falhas = sum(1 for r in usos if r["etapa"] == "nenhuma")
            m["llm_chamadas"], m["llm_falhas"] = len(usos), falhas
            if usos and falhas / len(usos) > 0.10:
                m["llm_invalido"] = True
                saida(f"  ATENÇÃO: o LLM falhou em {falhas} de {len(usos)} chamadas; este resultado não mede o LLM.")
        resultados[rotulo], registros[rotulo] = m, regs
        saida(f"{rotulo:<14} F1={m['f1_macro']:.3f} {_ic(m['f1_ic95'])} FAR={_pct(m['far'])} "
              f"FRR={_pct(m['frr'])} disparo={_pct(m['disparo_errado'])} top3={_pct(m['top3'])} "
              f"p95={m['ms_p95']:.1f}ms treino={treino:.2f}s")

    vencedor, explicacao = escolher(resultados)
    erros = []
    if vencedor:
        todos_erros = [r for r in registros[vencedor]
                       if (r["previsto"] not in r["esperados"]) and not (r["tipo"] == "fora_escopo" and r["previsto"] is None)]
        erros = random.Random(42).sample(todos_erros, min(10, len(todos_erros)))
    hoje = datetime.date.today().isoformat()
    info = {"data": hoje, "fluxos": os.path.relpath(caminho_fluxos, config.PASTA),
            "dados": os.path.relpath(caminho_dados, config.PASTA), "n_fluxos": len(fluxos),
            "n_treino": len(amostras_de_treino(fluxos)[0]), "n_itens": len(itens),
            "n_escopo": sum(i["tipo"] not in ("fora_escopo", "multi") for i in itens),
            "n_fora": sum(i["tipo"] == "fora_escopo" for i in itens),
            "n_multi": sum(i["tipo"] == "multi" for i in itens), "automacoes": sorted(automacoes),
            "maquina": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}"}
    os.makedirs(pasta_saida, exist_ok=True)
    base = os.path.join(pasta_saida, f"benchmark_{hoje}{sufixo}")
    with open(base + ".md", "w", encoding="utf-8") as arq:
        arq.write(relatorio_md(info, resultados, nao_avaliados, vencedor, explicacao, erros))
    with open(base + ".json", "w", encoding="utf-8") as arq:
        if cliente is not None:
            info["llm"] = {"host": cliente.host, "modelo": cliente.modelo, "timeout": cliente.timeout,
                           "estatisticas": cliente.resumo_estatisticas()}
        json.dump({"info": info, "resultados": resultados, "nao_avaliados": nao_avaliados,
                   "vencedor": vencedor, "explicacao": explicacao, "erros_vencedor": erros,
                   "parametros": todos}, arq, ensure_ascii=False, indent=2)
    saida(f"\nVencedor: {vencedor}\n{explicacao}\nRelatório: {base}.md")
    return resultados, vencedor


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m helpjira.classificacao.avaliar", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--verificar-dados", action="store_true", help="confere os conjuntos de avaliação")
    parser.add_argument("--fluxos", help="arquivo de fluxos (com --dados)")
    parser.add_argument("--dados", help="arquivo .jsonl de avaliação")
    parser.add_argument("--metodos", default=METODOS_PADRAO, help="lista separada por vírgulas")
    parser.add_argument("--saida", default="docs/resultados/", help="pasta do relatório")
    parser.add_argument("--sufixo", default="", help="sufixo do nome do relatório (ex.: _legado)")
    parser.add_argument("--llm-timeout", type=float, default=60, help="segundos por chamada ao LLM no benchmark")
    args = parser.parse_args(argv)

    if args.verificar_dados:
        pares = None
        if args.dados:
            fluxos = args.fluxos or config.ARQUIVO_FLUXOS
            pares = [(config.caminho_do_projeto(args.dados), config.caminho_do_projeto(fluxos))]
        return 1 if verificar_dados(pares) else 0
    if args.dados:
        from helpjira.classificacao.registro import validar_nome

        metodos = [m.strip() for m in args.metodos.split(",") if m.strip()]
        for m in metodos:
            validar_nome(m)
        fluxos = config.caminho_do_projeto(args.fluxos or config.ARQUIVO_FLUXOS)
        benchmark(fluxos, config.caminho_do_projeto(args.dados), metodos, config.caminho_do_projeto(args.saida),
                  args.sufixo, llm_timeout=args.llm_timeout)
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
