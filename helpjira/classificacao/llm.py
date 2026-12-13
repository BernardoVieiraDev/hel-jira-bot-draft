"""
llm: classificador só-LLM (para COMPARAÇÃO no benchmark; não é recomendado como padrão).

Prompt com a lista de tópicos (id + título + descrição, sem exemplos) e a mensagem; saída
com JSON Schema e temperature 0: {"flow_id", "confianca": alta|media|baixa, "segundo_assunto"}.
flow_id fora da lista -> tratado como "Nenhuma das opções". Sem Ollama -> "Nenhuma das opções"
com etapa "llm_indisponivel".
"""
from helpjira.classificacao.base import ClassificadorBase, Resultado
from helpjira.llm import prompts
from helpjira.llm.cliente import obter_cliente

CONFIANCA = {"alta": 0.9, "media": 0.6, "baixa": 0.3}


class ClassificadorLLM(ClassificadorBase):
    nome = "llm"
    PADROES = {}

    def __init__(self, cliente=None, **params):
        super().__init__(**params)
        self.cliente = cliente  # None = o cliente do bot (LLM_ATIVO)

    def _treinar(self, fluxos):
        self.fluxos = fluxos

    def pontuar(self, texto):
        cliente = self.cliente or obter_cliente()
        if cliente is None:
            return {"ok": False}
        dados = cliente.json(prompts.SISTEMA_CLASSIFICAR, prompts.usuario_classificar(texto, self.fluxos),
                             prompts.schema_classificar(self.ids), uso="classificar")
        if dados is None:
            return {"ok": False}
        return {"ok": True, **dados}

    def decidir(self, pontos):
        if not pontos["ok"]:
            return Resultado(None, 0.0, self.nome, "llm_indisponivel", "LLM indisponível", usou_llm=True)
        fid = pontos["flow_id"] if pontos["flow_id"] in self.ids else None
        segundo = pontos["segundo_assunto"] if pontos["segundo_assunto"] in self.ids else None
        conf = CONFIANCA.get(pontos["confianca"], 0.3)
        candidatos = []
        if fid:
            candidatos.append((fid, conf))
        if segundo and segundo != fid:
            candidatos.append((segundo, conf / 2))
        etapa = "llm" if fid else "nenhuma"
        return Resultado(fid, conf if fid else 0.0, self.nome, etapa, f"confiança {pontos['confianca']}",
                         candidatos, usou_llm=True, segundo=segundo if segundo != fid else None)
