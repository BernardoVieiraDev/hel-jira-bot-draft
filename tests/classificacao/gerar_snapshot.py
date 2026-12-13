"""
Gera o snapshot do classificador "atual" (algoritmo original) sobre o config/fluxos.json.

Foi rodado UMA vez, antes de mover o algoritmo para helpjira/classificacao/atual.py
(Fase 3 do plano). O test_atual.py compara a saída de hoje com esse arquivo: se mudar
qualquer flow_id, etapa, detalhe, nota ou a saída do --testar, o teste falha.

Uso (só se o comportamento mudar DE PROPÓSITO, com aprovação):
    python tests/classificacao/gerar_snapshot.py
"""
import contextlib
import io
import json
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, RAIZ)

ARQUIVO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "snapshot_atual.json")

# Mensagens usadas nos testes do Slack, no README e variações à mão (casos fáceis e difíceis).
EXTRAS = [
    "preciso reprocessar o SD-1",
    "meu iac travado IAC-5",
    "meu gestor está de férias, troca o aprovador do SD-7 para matrícula 123",
    "meu gestor está de férias, troca o aprovador do IAC-1",
    "meu gestor está de férias, troca o aprovador do SD-8 matricula 1",
    "obrigado, resolveu!",
    "o wifi do andar caiu?",
    "qual o ramal do RH?",
    "pode fechar o card SD-99 pra mim",
    "quero virar reporter do SD-12",
    "me coloca como relator do card IAC-3",
    "card GMS-10 parado há 3 dias",
    "o GCT-7 não anda",
    "preciso de acesso ao jira no projeto XPTO",
    "abri pedido no SailPoint e foi pro gestor errado",
    "o dba não aprovou meu acesso ao banco de dados ainda",
    "meu chamado foi cancelado automaticamente ontem",
    "líder não consegue aprovar, não aparece o botão",
    "o GBD-321 está em awaiting business approval faz uma semana",
    "",
    "   ",
    ":wave: <@U123>",
    "SD-1234",
    "aprovador",
    "reprocessa ai pfv o SD-77",
    "tá travado o IAC-9 desde ontem, alguém ajuda?",
]


def mensagens():
    from helpjira.classificador import CASOS_AUTOTESTE
    from helpjira.fluxos import carregar_fluxos

    lista = [c[0] for c in CASOS_AUTOTESTE] + EXTRAS
    for f in carregar_fluxos(os.path.join(RAIZ, "config", "fluxos.json")):
        lista += f["exemplos"] + f["palavras"] + [f["titulo"]]
    vistos, unicas = set(), []
    for m in lista:
        if m not in vistos:
            vistos.add(m)
            unicas.append(m)
    return unicas


def saida_testar(texto):
    """O que o `python main.py --testar texto` imprime (sem os logs)."""
    import main

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        main.imprimir_resultado(texto, main.classificar(texto))
    return buf.getvalue()


def gerar():
    from helpjira.classificador import classificar

    itens = []
    for texto in mensagens():
        r = classificar(texto)
        itens.append({"texto": texto, "resultado": r, "saida_testar": saida_testar(texto)})
    return itens


if __name__ == "__main__":
    os.environ.pop("FLUXOS_ARQUIVO", None)
    os.environ.pop("CLASSIFICADOR", None)
    itens = gerar()
    with open(ARQUIVO, "w", encoding="utf-8") as arq:
        json.dump(itens, arq, ensure_ascii=False, indent=1)
    print(f"{len(itens)} mensagens gravadas em {ARQUIVO}")
