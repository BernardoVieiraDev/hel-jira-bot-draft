"""Partes comuns dos métodos sobre TF-IDF (logreg, svm, knn)."""
import numpy as np

from helpjira.classificacao.base import ClassificadorBase, Resultado
from helpjira.classificacao.preprocessamento import amostras_de_treino, criar_vetorizador, preprocessar


class BaseTfidf(ClassificadorBase):
    """Treina o vetorizador (palavras e/ou caracteres) e guarda a matriz de treino."""

    def _vetorizar_treino(self, fluxos):
        self.textos, self.rotulos = amostras_de_treino(fluxos)
        self.vet = criar_vetorizador(self.params["visoes"])
        self.X = self.vet.fit_transform([preprocessar(t) for t in self.textos])
        self.rotulos_np = np.array(self.rotulos)
        return self.X, self.rotulos

    def _vetor(self, texto):
        return self.vet.transform([preprocessar(texto)])

    def _exemplo_mais_parecido(self, x, classe=None):
        """Texto de treino mais parecido (cosseno) com x, opcionalmente só da classe dada."""
        sims = (self.X @ x.T).toarray().ravel()
        if classe is not None:
            sims = np.where(self.rotulos_np == classe, sims, -1.0)
        i = int(np.argmax(sims))
        return self.textos[i], float(sims[i])

    def _resultado_por_limiar(self, notas, confianca, limiar, exemplo):
        """Resultado padrão: top-5 de `notas`; abaixo do limiar -> Nenhuma das opções."""
        candidatos = self.top(notas)
        vencedor = candidatos[0][0] if candidatos else None
        if vencedor is None or confianca < limiar:
            return Resultado(None, confianca, self.nome, "nenhuma", exemplo, candidatos)
        return Resultado(vencedor, confianca, self.nome, "modelo", exemplo, candidatos)
