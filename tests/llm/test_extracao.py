"""U2 (extração), U3 (dois pedidos) e U4 (resumo) com cliente falso."""
from helpjira.llm.cliente import ClienteLLMFalso
from helpjira.llm.dois_pedidos import confirmar_dois_pedidos
from helpjira.llm.extracao import extrair_faltantes
from helpjira.llm.resumo import resumir

AUTO = {"webhook_url": "x", "parametros": [
    {"nome": "card", "tipo": "card", "projetos": ["SD"]},
    {"nome": "matricula", "tipo": "numero"},
    {"nome": "motivo", "tipo": "texto", "obrigatorio": False},
]}


def test_so_pede_os_obrigatorios_que_faltam():
    c = ClienteLLMFalso([{"matricula": "4521"}])
    achados = extrair_faltantes(c, "troca pra matrícula quatro mil quinhentos e vinte e um", AUTO,
                                {"card": "SD-1", "matricula": "", "motivo": ""})
    assert achados == {"matricula": "4521"}
    _, usuario, schema = c.pedidos[0]
    assert list(schema["properties"]) == ["matricula"]


def test_valor_invalido_e_descartado():
    c = ClienteLLMFalso([{"card": "IAC-9", "matricula": "abc"}])
    assert extrair_faltantes(c, "texto", AUTO, {"card": "", "matricula": ""}) == {}


def test_sem_faltantes_nao_chama_o_llm():
    c = ClienteLLMFalso([{}])
    assert extrair_faltantes(c, "t", AUTO, {"card": "SD-1", "matricula": "1"}) == {}
    assert not c.pedidos


def test_falha_do_llm_nao_quebra():
    assert extrair_faltantes(ClienteLLMFalso([TimeoutError()]), "t", AUTO, {}) == {}
    assert extrair_faltantes(None, "t", AUTO, {}) == {}


def test_dois_pedidos():
    fa, fb = {"id": "a", "titulo": "Reabrir"}, {"id": "b", "titulo": "Prioridade"}
    c = ClienteLLMFalso([{"dois_pedidos": True, "trecho_a": "reabre o SD-55", "trecho_b": "sobe pra P1"}])
    assert confirmar_dois_pedidos(c, "reabre o SD-55 e sobe pra P1", fa, fb) == \
        {"trecho_a": "reabre o SD-55", "trecho_b": "sobe pra P1"}
    c2 = ClienteLLMFalso([{"dois_pedidos": False, "trecho_a": "", "trecho_b": ""}])
    assert confirmar_dois_pedidos(c2, "x", fa, fb) is None


def test_resumo_so_para_mensagens_longas_e_curto():
    c = ClienteLLMFalso([{"resumo": "Pede troca de aprovador " * 7, "pedido": "trocar o aprovador do SD-1"}])
    assert resumir(c, "curta") is None and not c.pedidos
    linha = resumir(c, "x" * 301)
    assert len(linha) <= 200 and linha.endswith("…")
    longo = ClienteLLMFalso([{"resumo": "a" * 201, "pedido": "x"}])  # fora do schema -> None
    assert resumir(longo, "x" * 301) is None
