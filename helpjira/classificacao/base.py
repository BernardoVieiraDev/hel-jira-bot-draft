"""
Contrato comum das estratégias de classificação (padrão Strategy).

Toda estratégia:
  - tem um `nome` ("atual", "tfidf_logreg", ...);
  - treina com a lista de fluxos (`treinar(fluxos)`);
  - classifica um texto bruto do Slack e devolve um `Resultado` (`classificar(texto)`).

As estratégias novas seguem duas etapas, para o ajuste de limiares ser barato:
  - `pontuar(texto)`  -> dict com o que o modelo calculou (sem limiar nenhum);
  - `decidir(pontos)` -> Resultado, aplicando os limiares (tau, sigma...).
`classificar()` = `decidir(pontuar(texto))` + medição do tempo.
"""
import time
from dataclasses import dataclass, field
from typing import Optional, Protocol

from helpjira.texto import normalizar


@dataclass
class Resultado:
    flow_id: Optional[str]          # None = "Nenhuma das opções"
    confianca: float                # 0..1 dentro do método (comparável só no mesmo método)
    metodo: str                     # "atual", "tfidf_logreg", ...
    etapa: str                      # "palavra_chave", "exemplo", "modelo", "llm", "nenhuma"...
    detalhe: Optional[str]          # explicação curta: palavra que bateu, exemplo mais parecido...
    candidatos: list = field(default_factory=list)  # top-5 [(id, pontuação)], do maior para o menor
    usou_llm: bool = False
    ms: float = 0.0                 # tempo gasto
    zona: str = ""                  # híbrido: "alta", "cinzenta" ou "baixa"
    segundo: Optional[str] = None   # segundo assunto forte (mensagem com dois pedidos), se houver

    def como_dict(self) -> dict:
        """Compatível com o dict antigo de classificar(): flow_id, etapa, detalhe, nota (= confianca)."""
        return {"flow_id": self.flow_id, "etapa": self.etapa, "detalhe": self.detalhe, "nota": self.confianca}


class Classificador(Protocol):
    nome: str

    def treinar(self, fluxos: list) -> None: ...

    def classificar(self, texto: str) -> Resultado: ...


class ClassificadorBase:
    """Base das estratégias novas: texto vazio -> None, medição de tempo, pontuar/decidir."""

    nome = "base"
    # Parâmetros aceitos e seus valores padrão (os ajustados ficam em config/classificacao.json).
    PADROES: dict = {}

    def __init__(self, **params):
        desconhecidos = set(params) - set(self.PADROES)
        if desconhecidos:
            raise ValueError(f"{self.nome}: parâmetros desconhecidos: {', '.join(sorted(desconhecidos))}")
        self.params = {**self.PADROES, **params}
        self.ids = []
        self.titulos = {}

    def treinar(self, fluxos):
        self.ids = [f["id"] for f in fluxos]
        self.titulos = {f["id"]: f["titulo"] for f in fluxos}
        self._treinar(fluxos)

    def _treinar(self, fluxos):
        raise NotImplementedError

    def pontuar(self, texto):
        raise NotImplementedError

    def decidir(self, pontos, **limiares):
        raise NotImplementedError

    def classificar(self, texto):
        inicio = time.perf_counter()
        if not normalizar(texto):
            r = Resultado(None, 0.0, self.nome, "nenhuma", "texto vazio")
        else:
            r = self.decidir(self.pontuar(texto))
        r.ms = (time.perf_counter() - inicio) * 1000
        return r

    # utilitário comum
    @staticmethod
    def top(pontuacoes, n=5):
        """[(id, nota)] ordenado do maior para o menor (empate: ordem dos fluxos)."""
        return sorted(pontuacoes.items(), key=lambda kv: -kv[1])[:n]
