"""
hibrido (v2): combina bm25, tfidf_logreg e tfidf_svm com um pequeno modelo que aprende EM
QUEM CONFIAR em cada situação (empilhamento / stacking).

Por que v2: no diagnóstico da validação, cada método acerta coisas diferentes
(bm25: paráfrase e assuntos vizinhos; logreg com pedaços de palavras: erros de digitação;
svm: mensagens com chave de card) e pelo menos um dos três acerta 96,5% das mensagens.
O v1 exigia que logreg e bm25 CONCORDASSEM, e jogava fora justamente esses casos.

Como funciona:
  1. Os três modelos pontuam a mensagem; os candidatos são os top-N de cada um.
  2. Para cada candidato, monta características (CARACTERISTICAS): nota relativa e absoluta
     do bm25, probabilidades do logreg e do svm, quantos modelos o colocam em 1º, fração de
     palavras desconhecidas (indica erro de digitação) e combinações delas, tamanho da
     mensagem, e sinais de "fora do escopo" (maior nota do bm25, maior probabilidade do logreg).
  3. Um modelo logístico (pesos em config/classificacao.json, aprendidos no ajuste com
     validação cruzada no treino + frases fora do escopo de dados/treino/) dá a nota final
     de 0 a 1 de cada candidato.
  4. Zonas: nota ≥ tau_alto -> responde (ALTA); < tau_baixo -> "Nenhuma das opções" +
     "Você quis dizer…?" (BAIXA); entre os dois (CINZENTA) -> com LLM ligado, desempate entre
     os top-4; sem LLM ou se ele falhar, igual à BAIXA.
"""
import math

from helpjira.classificacao.base import ClassificadorBase, Resultado
from helpjira.classificacao.bm25 import BM25
from helpjira.classificacao.preprocessamento import tokens
from helpjira.classificacao.tfidf_logreg import TfidfLogReg
from helpjira.classificacao.tfidf_svm import TfidfSVM
from helpjira.llm.cliente import obter_cliente
from helpjira.llm.desempate import desempatar

CARACTERISTICAS = (
    "bm25_rel", "bm25_top1", "bm25_abs", "lr_p", "lr_top1", "svm_p", "svm_top1", "votos",
    "oov", "oov_x_lr", "oov_x_svm", "oov_x_bm25", "curta", "bm25_max_abs", "lr_max", "svm_max",
)
# Pesos usados só se o ajuste ainda não rodou (média simples das três opiniões).
PESOS_PADRAO = {"bm25_rel": 2.0, "lr_p": 3.0, "svm_p": 3.0, "votos": 1.0, "_intercepto": -3.0}

_LIMIARES = ("tau", "minimo", "sigma")


def _sem_limiares(params):
    return {k: v for k, v in (params or {}).items() if k not in _LIMIARES and not k.startswith("_")}


def caracteristicas(base, classe):
    """Vetor (na ordem de CARACTERISTICAS) de um candidato, a partir das saídas dos três modelos."""
    nb, plr, psvm = base["notas_b"], base["probs_lr"], base["probs_svm"]
    max_b = base["max_b"]
    rel = nb.get(classe, 0.0) / max_b if max_b > 0 else 0.0
    lr, svm = plr.get(classe, 0.0), psvm.get(classe, 0.0)
    t_b, t_lr, t_svm = base["top1_b"] == classe, base["top1_lr"] == classe, base["top1_svm"] == classe
    oov = base["oov"]
    v = {
        "bm25_rel": rel, "bm25_top1": float(t_b), "bm25_abs": math.log1p(nb.get(classe, 0.0)),
        "lr_p": lr, "lr_top1": float(t_lr), "svm_p": svm, "svm_top1": float(t_svm),
        "votos": float(t_b + t_lr + t_svm), "oov": oov,
        "oov_x_lr": oov * lr, "oov_x_svm": oov * svm, "oov_x_bm25": oov * rel,
        "curta": 1.0 / (1.0 + base["n_tokens"]), "bm25_max_abs": math.log1p(max_b),
        "lr_max": base["max_lr"], "svm_max": base["max_svm"],
    }
    return [v[c] for c in CARACTERISTICAS]


class Hibrido(ClassificadorBase):
    nome = "hibrido"
    PADROES = {
        "params_bm25": {}, "params_lr": {}, "params_svm": {}, "pesos": None,
        "tau_alto": 0.5, "tau_baixo": 0.3, "usar_llm": True, "n_candidatos": 6,
    }

    def __init__(self, cliente=None, **params):
        super().__init__(**params)
        self.cliente = cliente  # None = o cliente do bot (só se o LLM estiver ligado)
        pesos = self.params["pesos"] or PESOS_PADRAO
        self._w = [float(pesos.get(c, 0.0)) for c in CARACTERISTICAS]
        self._b = float(pesos.get("_intercepto", 0.0))

    def _treinar(self, fluxos):
        self.bm25 = BM25(**_sem_limiares(self.params["params_bm25"]))
        self.lr = TfidfLogReg(**_sem_limiares(self.params["params_lr"]))
        self.svm = TfidfSVM(**dict(_sem_limiares(self.params["params_svm"]), calibrado=True))
        for m in (self.bm25, self.lr, self.svm):
            m.treinar(fluxos)
        self.vocabulario = set(self.bm25.indice.idf)
        self.fluxos_por_id = {f["id"]: f for f in fluxos}

    # -- saídas dos três modelos ------------------------------------------------
    def saidas_base(self, texto):
        notas_b, exemplos_b = self.bm25.notas_por_topico(texto)
        probs_lr, _ = self.lr.probabilidades(texto)
        probs_svm, _ = self.svm.probabilidades(texto)
        toks = tokens(texto)
        n = self.params["n_candidatos"]
        tops = [sorted(d, key=lambda c: -d[c])[:n] for d in (notas_b, probs_lr, probs_svm)]
        candidatos = list(dict.fromkeys(c for lista in tops for c in lista))
        max_b = max(notas_b.values(), default=0.0)
        return {
            "texto": texto, "notas_b": notas_b, "exemplos_b": exemplos_b, "probs_lr": probs_lr,
            "probs_svm": probs_svm, "candidatos": candidatos, "max_b": max_b,
            "top1_b": tops[0][0] if max_b > 0 else None, "top1_lr": tops[1][0], "top1_svm": tops[2][0],
            "max_lr": max(probs_lr.values()), "max_svm": max(probs_svm.values()),
            "oov": (sum(t not in self.vocabulario for t in toks) / len(toks)) if toks else 1.0,
            "n_tokens": len(toks),
        }

    def _nota(self, x):
        z = self._b + sum(w * v for w, v in zip(self._w, x))
        return 1.0 / (1.0 + math.exp(-z))

    def pontuar(self, texto):
        base = self.saidas_base(texto)
        notas = {c: self._nota(caracteristicas(base, c)) for c in base["candidatos"]}
        return {"texto": texto, "notas": notas, "exemplos_b": base["exemplos_b"]}

    # -- decisão ------------------------------------------------------------------
    def _cliente(self, usar_llm):
        if not usar_llm:
            return None
        return self.cliente or obter_cliente()

    def decidir(self, pontos, tau_alto=None, tau_baixo=None, usar_llm=None):
        tau_alto = self.params["tau_alto"] if tau_alto is None else tau_alto
        tau_baixo = self.params["tau_baixo"] if tau_baixo is None else tau_baixo
        usar_llm = self.params["usar_llm"] if usar_llm is None else usar_llm
        notas = pontos["notas"]
        candidatos = self.top(notas)
        top1, nota1 = candidatos[0]
        top2, nota2 = candidatos[1] if len(candidatos) > 1 else (None, 0.0)
        exemplo = pontos["exemplos_b"].get(top1)

        if nota1 >= tau_alto:
            segundo = top2 if top2 and nota2 >= tau_alto else None
            return Resultado(top1, nota1, self.nome, "modelo", exemplo, candidatos, zona="alta", segundo=segundo)
        if nota1 < tau_baixo:
            return Resultado(None, nota1, self.nome, "nenhuma", exemplo, candidatos, zona="baixa")

        cliente = self._cliente(usar_llm)
        if cliente is None:
            return Resultado(None, nota1, self.nome, "nenhuma", exemplo, candidatos, zona="cinzenta")
        escolha = desempatar(cliente, pontos["texto"], [self.fluxos_por_id[i] for i, _ in candidatos[:4]])
        if escolha is None:  # timeout, JSON inválido, LLM desligado: segue como BAIXA
            return Resultado(None, nota1, self.nome, "nenhuma", exemplo, candidatos, usou_llm=True, zona="cinzenta")
        fid, segundo = escolha
        if fid is None:
            return Resultado(None, nota1, self.nome, "llm", "LLM: nenhum dos candidatos", candidatos,
                             usou_llm=True, zona="cinzenta")
        return Resultado(fid, notas.get(fid, nota1), self.nome, "llm", pontos["exemplos_b"].get(fid), candidatos,
                         usou_llm=True, zona="cinzenta", segundo=segundo)
