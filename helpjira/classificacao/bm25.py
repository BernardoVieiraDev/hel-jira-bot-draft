"""
bm25: BM25 Okapi implementado aqui (sem dependências). Cada amostra de treino (exemplo,
palavra-chave, título, descrição) é um documento; tokens de palavra do pré-processamento.

    idf(t)  = ln(1 + (N − df + 0.5) / (df + 0.5))
    nota(d) = Σ_{t ∈ consulta} idf(t) · tf·(k1+1) / (tf + k1·(1 − b + b·|d|/média))

Pontuação do tópico = máximo dos seus documentos ("max") ou soma dos 3 melhores ("soma_top3").
Confiança = top1 / (top1 + top2). Rejeita se confiança < `tau` ou top1 < `minimo`.
`detalhe` = o exemplo mais parecido do tópico vencedor.

Zona cinzenta (opcional, como no híbrido): mensagens que seriam rejeitadas mas têm confiança
>= `tau_cinza` vão para o LLM escolher entre os top-4 — só com `usar_llm` e o LLM ligado.
Sem LLM (ou se ele falhar), continuam como "Nenhuma das opções".
"""
import math
from collections import Counter, defaultdict

from helpjira.classificacao.base import ClassificadorBase, Resultado
from helpjira.classificacao.preprocessamento import amostras_de_treino, tokens
from helpjira.llm.cliente import obter_cliente
from helpjira.llm.desempate import desempatar


class IndiceBM25:
    """Índice invertido BM25 Okapi sobre listas de tokens."""

    def __init__(self, documentos, k1=1.5, b=0.75):
        self.k1, self.b = k1, b
        self.n = len(documentos)
        self.tamanhos = [len(d) for d in documentos]
        self.media = (sum(self.tamanhos) / self.n) if self.n else 0.0
        self.postings = defaultdict(list)  # termo -> [(doc, tf)]
        for i, doc in enumerate(documentos):
            for termo, tf in Counter(doc).items():
                self.postings[termo].append((i, tf))
        self.idf = {t: math.log(1.0 + (self.n - len(p) + 0.5) / (len(p) + 0.5)) for t, p in self.postings.items()}

    def notas(self, consulta):
        """Lista com a nota BM25 de cada documento para a consulta (termos repetidos contam uma vez)."""
        notas = [0.0] * self.n
        if not self.media:
            return notas
        for termo in set(consulta):
            idf = self.idf.get(termo)
            if idf is None:
                continue
            for i, tf in self.postings[termo]:
                norma = self.k1 * (1.0 - self.b + self.b * self.tamanhos[i] / self.media)
                notas[i] += idf * tf * (self.k1 + 1.0) / (tf + norma)
        return notas


class BM25(ClassificadorBase):
    nome = "bm25"
    PADROES = {"k1": 1.5, "b": 0.75, "agregacao": "max", "tau": 0.0, "minimo": 0.0,
               "tau_cinza": None, "usar_llm": False}

    def __init__(self, cliente=None, **params):
        super().__init__(**params)
        self.cliente = cliente  # None = o cliente do bot (só se o LLM estiver ligado)

    def _treinar(self, fluxos):
        self.fluxos_por_id = {f["id"]: f for f in fluxos}
        if self.params["agregacao"] not in ("max", "soma_top3"):
            raise ValueError("bm25: agregacao deve ser 'max' ou 'soma_top3'")
        self.textos, self.rotulos = amostras_de_treino(fluxos)
        self.indice = IndiceBM25([tokens(t) for t in self.textos], self.params["k1"], self.params["b"])

    def notas_por_topico(self, texto):
        """({id: nota do tópico}, {id: texto do melhor documento})."""
        por_doc = self.indice.notas(tokens(texto))
        listas = defaultdict(list)
        melhor = {}
        for i, nota in enumerate(por_doc):
            c = self.rotulos[i]
            listas[c].append(nota)
            if c not in melhor or nota > melhor[c][0]:
                melhor[c] = (nota, self.textos[i])
        if self.params["agregacao"] == "max":
            notas = {c: max(v) for c, v in listas.items()}
        else:
            notas = {c: sum(sorted(v, reverse=True)[:3]) for c, v in listas.items()}
        return notas, {c: t for c, (_, t) in melhor.items()}

    def pontuar(self, texto):
        notas, exemplos = self.notas_por_topico(texto)
        ordem = sorted(notas.values(), reverse=True)
        top1 = ordem[0] if ordem else 0.0
        top2 = ordem[1] if len(ordem) > 1 else 0.0
        confianca = top1 / (top1 + top2) if top1 > 0 else 0.0
        return {"texto": texto, "notas": notas, "exemplos": exemplos, "confianca": confianca, "top1": top1}

    def decidir(self, pontos, tau=None, minimo=None, tau_cinza=None, usar_llm=None):
        tau = self.params["tau"] if tau is None else tau
        minimo = self.params["minimo"] if minimo is None else minimo
        tau_cinza = self.params["tau_cinza"] if tau_cinza is None else tau_cinza
        usar_llm = self.params["usar_llm"] if usar_llm is None else usar_llm
        candidatos = self.top(pontos["notas"])
        vencedor = candidatos[0][0] if candidatos and pontos["top1"] > 0 else None
        exemplo = pontos["exemplos"].get(vencedor) if vencedor else None
        conf = pontos["confianca"]
        if vencedor is not None and conf >= tau and pontos["top1"] >= minimo:
            return Resultado(vencedor, conf, self.nome, "exemplo", exemplo, candidatos, zona="alta")
        if vencedor is None or tau_cinza is None or conf < tau_cinza:
            return Resultado(None, conf, self.nome, "nenhuma", exemplo, candidatos, zona="baixa")
        # Zona cinzenta: rejeitada, mas perto do limiar.
        cliente = (self.cliente or obter_cliente()) if usar_llm else None
        if cliente is None:
            return Resultado(None, conf, self.nome, "nenhuma", exemplo, candidatos, zona="cinzenta")
        escolha = desempatar(cliente, pontos["texto"], [self.fluxos_por_id[i] for i, _ in candidatos[:4]])
        if escolha is None:
            return Resultado(None, conf, self.nome, "nenhuma", exemplo, candidatos, usou_llm=True, zona="cinzenta")
        fid, segundo = escolha
        if fid is None:
            return Resultado(None, conf, self.nome, "llm", "LLM: nenhum dos candidatos", candidatos,
                             usou_llm=True, zona="cinzenta")
        return Resultado(fid, conf, self.nome, "llm", pontos["exemplos"].get(fid), candidatos,
                         usou_llm=True, zona="cinzenta", segundo=segundo)
