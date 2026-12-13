"""
tfidf_svm: TF-IDF (palavras + caracteres) + SVM linear (LinearSVC).

Confiança:
  - calibrado=False: margem entre o 1º e o 2º da decision_function, levada a 0..1 com
    sigmoide (2·sigmoide(margem) − 1);
  - calibrado=True: CalibratedClassifierCV(cv=3) e a maior probabilidade.
Abaixo de `tau` -> "Nenhuma das opções".
"""
import math

from helpjira.classificacao._tfidf import BaseTfidf


class TfidfSVM(BaseTfidf):
    nome = "tfidf_svm"
    PADROES = {"C": 0.5, "visoes": "palavras+caracteres", "calibrado": False, "tau": 0.0}

    def _treinar(self, fluxos):
        from sklearn.calibration import CalibratedClassifierCV
        from sklearn.svm import LinearSVC

        X, y = self._vetorizar_treino(fluxos)
        svm = LinearSVC(C=self.params["C"], class_weight="balanced", random_state=42, max_iter=5000)
        if self.params["calibrado"]:
            self.modelo = CalibratedClassifierCV(svm, cv=3)
        else:
            self.modelo = svm
        self.modelo.fit(X, y)

    def probabilidades(self, texto):
        """{id: probabilidade} (só com calibrado=True; usado pelo híbrido H3)."""
        x = self._vetor(texto)
        if not self.params["calibrado"]:
            raise ValueError("tfidf_svm sem calibração não dá probabilidades; use calibrado=True")
        return dict(zip(self.modelo.classes_, map(float, self.modelo.predict_proba(x)[0]))), x

    def pontuar(self, texto):
        x = self._vetor(texto)
        if self.params["calibrado"]:
            notas = dict(zip(self.modelo.classes_, map(float, self.modelo.predict_proba(x)[0])))
            ordem = sorted(notas.values(), reverse=True)
            confianca = ordem[0]
        else:
            notas = dict(zip(self.modelo.classes_, map(float, self.modelo.decision_function(x)[0])))
            ordem = sorted(notas.values(), reverse=True)
            margem = ordem[0] - (ordem[1] if len(ordem) > 1 else 0.0)
            confianca = 2.0 / (1.0 + math.exp(-margem)) - 1.0
        vencedor = max(notas, key=notas.get)
        exemplo, _ = self._exemplo_mais_parecido(x, vencedor)
        return {"notas": notas, "confianca": confianca, "exemplo": exemplo}

    def decidir(self, pontos, tau=None):
        tau = self.params["tau"] if tau is None else tau
        return self._resultado_por_limiar(pontos["notas"], pontos["confianca"], tau, pontos["exemplo"])
