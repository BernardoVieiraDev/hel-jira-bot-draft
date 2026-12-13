"""
tfidf_logreg: TF-IDF (palavras 1-2 + caracteres 3-5) + regressão logística.
Confiança = maior probabilidade; abaixo de `tau` -> "Nenhuma das opções".
"""
from helpjira.classificacao._tfidf import BaseTfidf
from helpjira.classificacao.preprocessamento import regressao_logistica


class TfidfLogReg(BaseTfidf):
    nome = "tfidf_logreg"
    PADROES = {"C": 2.0, "visoes": "palavras+caracteres", "tau": 0.0}

    def _treinar(self, fluxos):
        X, y = self._vetorizar_treino(fluxos)
        self.modelo = regressao_logistica(self.params["C"], class_weight="balanced", max_iter=2000,
                                          random_state=42)
        self.modelo.fit(X, y)

    def probabilidades(self, texto):
        """{id: probabilidade} (usado também pelo híbrido)."""
        x = self._vetor(texto)
        return dict(zip(self.modelo.classes_, map(float, self.modelo.predict_proba(x)[0]))), x

    def pontuar(self, texto):
        notas, x = self.probabilidades(texto)
        vencedor = max(notas, key=notas.get)
        exemplo, _ = self._exemplo_mais_parecido(x, vencedor)
        return {"notas": notas, "confianca": notas[vencedor], "exemplo": exemplo}

    def decidir(self, pontos, tau=None):
        tau = self.params["tau"] if tau is None else tau
        return self._resultado_por_limiar(pontos["notas"], pontos["confianca"], tau, pontos["exemplo"])
