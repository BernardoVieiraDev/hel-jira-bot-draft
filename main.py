"""
HelpJira — arquivo principal.

Uso:
  python main.py                       -> sobe o bot no Slack (Socket Mode)
  python main.py --testar "mensagem"   -> mostra fluxo, modo e parâmetros (não dispara nada)
  python main.py --disparar "mensagem" -> classifica e DISPARA a automação de verdade (sem Slack)
  python main.py --autoteste           -> roda os casos documentados do classificador

Opções que valem só naquela execução (antes ou depois do comando; sobrescrevem o .env):
  --fluxos CAMINHO        arquivo de fluxos (padrão: FLUXOS_ARQUIVO ou config/fluxos.json)
  --classificador NOME    estratégia: atual, tfidf_logreg, tfidf_svm, bm25, knn, hibrido, llm
                          (padrão: CLASSIFICADOR ou "atual")
  ex.: python main.py --testar "..." --classificador hibrido --fluxos config/fluxos_itsm.json

Configuração: .env (tokens e segredos) e config/fluxos.json (fluxos e automações).
Detalhes no README.md; orientações para agentes no AGENTS.md.
"""
import logging
import os
import sys

from helpjira import config
from helpjira.classificacao.registro import nomes_validos, obter_classificador
from helpjira.classificador import CASOS_AUTOTESTE, classificar
from helpjira.fluxos import fluxo_por_id
from helpjira.jira import disparar_automacao
from helpjira.parametros import (
    automacao_do_fluxo,
    extrair_parametros,
    modo_da_automacao,
    parametros_da_automacao,
    validar_parametros,
)
from helpjira.slack.app import iniciar_slack


def imprimir_resultado(texto, resultado):
    fluxo = fluxo_por_id(resultado["flow_id"])
    auto = automacao_do_fluxo(fluxo)
    print(f"Mensagem : {texto}")
    print(f"Fluxo    : {resultado['flow_id'] or 'Nenhuma das opções'}")
    print(f"Etapa    : {resultado['etapa']}")
    print(f"Detalhe  : {resultado['detalhe']}")
    print(f"Nota     : {resultado['nota']:.3f}")
    print(f"Automação: {modo_da_automacao(auto) if auto else 'não'}")
    if auto:
        valores, erros = validar_parametros(auto, extrair_parametros(auto, texto))
        for p in parametros_da_automacao(auto):
            nome = p["nome"]
            situacao = f"ERRO: {erros[nome]}" if nome in erros else "ok"
            print(f"  {nome:<12} = {valores.get(nome) or '-':<20} ({situacao})")


def imprimir_extras(r):
    """Linhas a mais para as estratégias novas (o "atual" imprime exatamente como antes)."""
    if r.metodo == "atual":
        return
    candidatos = ", ".join(f"{c} ({n:.2f})" for c, n in r.candidatos[:3])
    print(f"Método   : {r.metodo}" + (f" (zona {r.zona})" if r.zona else "") + f", {r.ms:.1f} ms"
          + (", usou LLM" if r.usou_llm else ""))
    print(f"Top-3    : {candidatos or '-'}")


def autoteste():
    """Casos documentados do classificador "atual" no config/fluxos.json original (sempre esses)."""
    config.ARQUIVO_FLUXOS = config.ARQUIVO_FLUXOS_PADRAO
    config.CLASSIFICADOR = "atual"
    print("(casos do classificador \"atual\" com config/fluxos.json)\n")
    falhas = 0
    for i, (texto, fluxo_esperado, etapa_esperada) in enumerate(CASOS_AUTOTESTE, 1):
        r = classificar(texto)
        ok = r["etapa"] == etapa_esperada and (fluxo_esperado == "*" or r["flow_id"] == fluxo_esperado)
        falhas += not ok
        print(f"--- Caso {i}: {'OK' if ok else 'DIFERENTE DO ESPERADO'}")
        imprimir_resultado(texto, r)
        if not ok:
            esperado = "qualquer fluxo" if fluxo_esperado == "*" else (fluxo_esperado or "Nenhuma das opções")
            print(f"Esperado : {esperado} ({etapa_esperada})")
        print()
    print(f"{len(CASOS_AUTOTESTE) - falhas}/{len(CASOS_AUTOTESTE)} casos conforme o esperado.")
    return falhas == 0


# Estratégias aceitas em --classificador / CLASSIFICADOR.
CLASSIFICADORES_VALIDOS = nomes_validos()


def aplicar_opcoes(args):
    """
    Lê as opções globais (--fluxos, --classificador), em qualquer posição, aplica em config
    só nesta execução e devolve o resto (o comando). Erros saem com mensagem clara.
    """
    args, resto = list(args), []
    while args:
        item = args.pop(0)
        if item not in ("--fluxos", "--classificador"):
            resto.append(item)
            continue
        if not args:
            sys.exit(f"Uso: python main.py {item} VALOR [comando]")
        valor = args.pop(0)
        if item == "--fluxos":
            config.ARQUIVO_FLUXOS = config.caminho_do_projeto(valor)
        else:
            config.CLASSIFICADOR = valor.strip()
    args = resto
    if not os.path.isfile(config.ARQUIVO_FLUXOS):
        sys.exit(f"Erro: arquivo de fluxos não encontrado: {config.ARQUIVO_FLUXOS}")
    if config.CLASSIFICADOR not in CLASSIFICADORES_VALIDOS:
        sys.exit(f"Erro: classificador desconhecido: {config.CLASSIFICADOR!r}. "
                 f"Use um destes: {', '.join(CLASSIFICADORES_VALIDOS)}")
    return args


def main():
    config.configurar_log()
    args = aplicar_opcoes(sys.argv[1:])
    padrao = (config.ARQUIVO_FLUXOS == config.ARQUIVO_FLUXOS_PADRAO and config.CLASSIFICADOR == "atual")
    if args and not padrao:  # comandos de terminal: só avisa quando não é a configuração padrão
        logging.getLogger("main").info("fluxos=%s classificador=%s",
                                       os.path.relpath(config.ARQUIVO_FLUXOS, config.PASTA), config.CLASSIFICADOR)
    try:
        if args and args[0] in ("--testar", "--disparar"):
            if len(args) < 2:
                sys.exit(f'Uso: python main.py {args[0]} "texto da mensagem"')
            texto = " ".join(args[1:])
            completo = obter_classificador().classificar(texto)
            resultado = completo.como_dict()
            imprimir_resultado(texto, resultado)
            imprimir_extras(completo)
            if args[0] == "--disparar":
                fluxo = fluxo_por_id(resultado["flow_id"])
                auto = automacao_do_fluxo(fluxo)
                if auto is None:
                    sys.exit("\nEsse fluxo não tem automação configurada (webhook_url vazio ou ausente).")
                valores, erros = validar_parametros(auto, extrair_parametros(auto, texto))
                if erros:
                    sys.exit("\nNão disparei: faltam ou estão incorretos os parâmetros: " + ", ".join(erros))
                ok, detalhe = disparar_automacao(fluxo, valores, texto, "terminal", "terminal")
                print(f"\nDisparo  : {'OK' if ok else 'FALHOU'} ({detalhe})")
                print("Confira o audit log da regra no Jira para ver se ela rodou.")
        elif args and args[0] == "--autoteste":
            sys.exit(0 if autoteste() else 1)
        else:
            iniciar_slack()
    except ValueError as e:
        sys.exit(f"Erro no fluxos.json: {e}")


if __name__ == "__main__":
    main()
