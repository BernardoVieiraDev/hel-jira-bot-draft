"""
Estratégia "atual": o ALGORITMO ORIGINAL do bot, movido de helpjira/classificador.py SEM
mudança de lógica. É a linha de base: não "melhore" este arquivo; melhorias vão em
estratégias novas (ver AGENTS.md).

  Etapa 1: palavras-chave por trecho (substring); vence a palavra-chave mais longa;
           empate -> primeiro fluxo da lista. Se algo bater, o resultado é final.
  Etapa 2: (só se nenhuma palavra-chave bateu) compara com os exemplos:
           nota = (Jaccard de palavras + difflib.SequenceMatcher) / 2; vence a maior nota;
           abaixo de LIMIAR_EXEMPLOS -> "Nenhuma das opções".
"""
import difflib
import time

from helpjira.classificacao.base import Resultado
from helpjira.config import LIMIAR_EXEMPLOS
from helpjira.fluxos import obter_fluxos
from helpjira.texto import normalizar


def buscar_por_palavras(texto_norm, fluxos=None):
    """
    Etapa 1: busca de palavras-chave por trecho (substring).
    Retorna (fluxo, palavra) do vencedor ou (None, None) se nada bateu.
    Vence a palavra-chave mais longa; empate -> primeiro fluxo da lista.
    """
    fluxos = obter_fluxos() if fluxos is None else fluxos
    vencedor, palavra_vencedora = None, None
    for fluxo in fluxos:
        # Palavra-chave mais longa deste fluxo que aparece no texto.
        maior = None
        for palavra in fluxo["palavras"]:
            p = normalizar(palavra)
            if p and p in texto_norm:
                if maior is None or len(p) > len(maior):
                    maior = p
        # Só troca o vencedor se for estritamente mais longa (empate mantém o primeiro).
        if maior is not None and (palavra_vencedora is None or len(maior) > len(palavra_vencedora)):
            vencedor, palavra_vencedora = fluxo, maior
    return vencedor, palavra_vencedora


def _nota_par(mensagem, exemplo):
    """Média entre Jaccard de palavras e SequenceMatcher de letras."""
    a, b = set(mensagem.split()), set(exemplo.split())
    uniao = a | b
    palavras_em_comum = len(a & b) / len(uniao) if uniao else 0.0
    semelhanca_letras = difflib.SequenceMatcher(None, mensagem, exemplo).ratio()
    return (palavras_em_comum + semelhanca_letras) / 2


def buscar_por_exemplos(texto_norm, fluxos=None):
    """
    Etapa 2: compara a mensagem com todos os exemplos de todos os fluxos.
    Retorna (fluxo, exemplo, nota) com a maior nota; empate -> primeiro fluxo.
    Não aplica o limiar (isso é feito em classificar).
    """
    fluxos = obter_fluxos() if fluxos is None else fluxos
    melhor_fluxo, melhor_exemplo, melhor_nota = None, None, -1.0
    for fluxo in fluxos:
        nota_fluxo, exemplo_fluxo = -1.0, None
        for exemplo in fluxo["exemplos"]:
            ex = normalizar(exemplo)
            nota = _nota_par(texto_norm, ex)
            if nota > nota_fluxo:
                nota_fluxo, exemplo_fluxo = nota, ex
        if nota_fluxo > melhor_nota:
            melhor_fluxo, melhor_exemplo, melhor_nota = fluxo, exemplo_fluxo, nota_fluxo
    return melhor_fluxo, melhor_exemplo, max(melhor_nota, 0.0)


def classificar_com_fluxos(texto, fluxos):
    """Classifica uma mensagem (texto bruto) e retorna um dicionário com o resultado."""
    texto_norm = normalizar(texto)

    # Etapa 1 — palavras-chave (resultado final se algo bater).
    fluxo, palavra = buscar_por_palavras(texto_norm, fluxos)
    if fluxo is not None:
        return {"flow_id": fluxo["id"], "etapa": "palavra_chave", "detalhe": palavra, "nota": 1.0}

    # Etapa 2 — exemplos.
    fluxo, exemplo, nota = buscar_por_exemplos(texto_norm, fluxos)
    if fluxo is not None and nota >= LIMIAR_EXEMPLOS:
        return {"flow_id": fluxo["id"], "etapa": "exemplo", "detalhe": exemplo, "nota": nota}

    # Nenhuma das opções (detalhe/nota mostram o exemplo mais próximo, para análise).
    return {"flow_id": None, "etapa": "nenhuma", "detalhe": exemplo, "nota": nota}


# Casos que documentam o comportamento atual, inclusive o erro conhecido do caso IAC
# (palavra-chave mais longa vence). Usados pelo --autoteste e pelos testes.
# None = "Nenhuma das opções"; "*" = qualquer fluxo, desde que decidido pela etapa de exemplos.
CASOS_AUTOTESTE = [
    ("meu gestor está de férias, como altero o aprovador?", "aprovador_ferias", "palavra_chave"),
    ("Preciso reprocessar o card SD-4410", "reprocessamento", "palavra_chave"),
    ("O IAC-2231 está travado e apareceu cancelado automaticamente no histórico",
     "cancelado_automaticamente", "palavra_chave"),
    ("card gbd parado em awaiting business approval", "fluxo_gbd", "palavra_chave"),
    ("abri um chamado de acesso e o líder não consegue ver nada pra aprovar", "*", "exemplo"),
    ("bom dia pessoal", None, "nenhuma"),
]


class Atual:
    """
    Estratégia "atual". treinar() só guarda os fluxos.
    candidatos=True calcula também o top-5 por exemplo (só para o benchmark; o tempo `ms`
    é medido ANTES desse cálculo extra, para refletir o algoritmo original).
    """

    nome = "atual"
    PADROES = {"candidatos": False}

    def __init__(self, candidatos=False):
        self.params = {"candidatos": candidatos}
        self.fluxos = []

    def treinar(self, fluxos):
        self.fluxos = fluxos

    def classificar(self, texto):
        inicio = time.perf_counter()
        r = classificar_com_fluxos(texto, self.fluxos)
        ms = (time.perf_counter() - inicio) * 1000
        candidatos = self._candidatos(texto, r) if self.params["candidatos"] else []
        return Resultado(flow_id=r["flow_id"], confianca=r["nota"], metodo=self.nome, etapa=r["etapa"],
                         detalhe=r["detalhe"], candidatos=candidatos, ms=ms)

    def _candidatos(self, texto, r):
        """Top-5: o vencedor da palavra-chave (se houver) e depois os fluxos pela melhor nota de exemplo."""
        texto_norm = normalizar(texto)
        notas = {}
        for fluxo in self.fluxos:
            notas[fluxo["id"]] = max((_nota_par(texto_norm, normalizar(e)) for e in fluxo["exemplos"]), default=0.0)
        ordem = sorted(notas.items(), key=lambda kv: -kv[1])
        if r["etapa"] == "palavra_chave":
            ordem = [(r["flow_id"], 1.0)] + [(i, n) for i, n in ordem if i != r["flow_id"]]
        return ordem[:5]
