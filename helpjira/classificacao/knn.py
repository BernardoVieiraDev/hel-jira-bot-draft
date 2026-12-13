"""
knn: vizinhos mais próximos (cosseno) sobre o TF-IDF (palavras + caracteres).

Voto dos k vizinhos ponderado pela similaridade. Confiança = fração ponderada do vencedor.
Rejeita ("Nenhuma das opções") se o vizinho mais próximo tiver similaridade menor que `sigma`.
`detalhe` = o exemplo vizinho mais próximo ("parecida com ...").
Candidatos: as classes votadas (pela fração) e depois as demais, pela maior similaridade.
"""

from helpjira.classificacao._tfidf import BaseTfidf
from helpjira.classificacao.base import Resultado

class KNN(BaseTfidf):
    nome = "knn"
    PADROES = {"k": 5, "visoes": "palavras+caracteres", "sigma": 0.0}

    def _treinar(self, fluxos):
        from sklearn.neighbors import NearestNeighbors

        X, _ = self._vetorizar_treino(fluxos)
        self.vizinhos = NearestNeighbors(n_neighbors=min(self.params["k"], X.shape[0]),
                                         metric="cosine", algorithm="brute").fit(X)

    def pontuar(self, texto):
        x = self._vetor(texto)
        dist, idx = self.vizinhos.kneighbors(x)
        sims = 1.0 - dist[0]
        votos = {}
        for i, s in zip(idx[0], sims):
            votos[self.rotulos[i]] = votos.get(self.rotulos[i], 0.0) + max(float(s), 0.0)
        total = sum(votos.values())
        fracoes = {c: (v / total if total > 0 else 0.0) for c, v in votos.items()}
        # Demais classes, pela maior similaridade com algum exemplo delas (só para os candidatos).
        todas = (self.X @ x.T).toarray().ravel()
        maior = {}
        for c, s in zip(self.rotulos, todas):
            if s > maior.get(c, -1.0):
                maior[c] = float(s)
        return {"fracoes": fracoes, "maior_sim": maior, "sim_vizinho": float(sims[0]),
                "exemplo": self.textos[int(idx[0][0])]}

    def decidir(self, pontos, sigma=None):
        sigma = self.params["sigma"] if sigma is None else sigma
        fracoes = pontos["fracoes"]
        votadas = sorted(fracoes.items(), key=lambda kv: (-kv[1], -pontos["maior_sim"].get(kv[0], 0.0)))
        resto = sorted(((c, s) for c, s in pontos["maior_sim"].items() if c not in fracoes), key=lambda kv: -kv[1])
        candidatos = (votadas + [(c, 0.0) for c, _ in resto])[:5]
        vencedor, confianca = votadas[0] if votadas else (None, 0.0)
        if vencedor is None or pontos["sim_vizinho"] < sigma:
            return Resultado(None, confianca, self.nome, "nenhuma", pontos["exemplo"], candidatos)
        return Resultado(vencedor, confianca, self.nome, "exemplo", pontos["exemplo"], candidatos)

