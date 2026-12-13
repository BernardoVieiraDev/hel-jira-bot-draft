"""Cliente do LLM com cliente falso (sem Ollama): sucesso, erros, cache e circuit breaker."""
import json

import pytest

from helpjira.llm import cliente as modulo
from helpjira.llm.cliente import ClienteLLMFalso, obter_cliente, definir_cliente, validar_schema
from helpjira.llm.desempate import desempatar
from helpjira.llm.prompts import limpar_para_llm

SCHEMA = {"type": "object", "properties": {"flow_id": {"type": "string", "enum": ["a", "b", "nenhum"]}},
          "required": ["flow_id"]}
FLUXOS = [{"id": "a", "titulo": "A"}, {"id": "b", "titulo": "B"}]


def test_sucesso_e_cache():
    c = ClienteLLMFalso([{"flow_id": "a"}])
    assert c.json("s", "msg", SCHEMA, uso="t") == {"flow_id": "a"}
    assert c.json("s", "msg ", SCHEMA, uso="t") == {"flow_id": "a"}  # cache (mesma mensagem)
    assert len(c.pedidos) == 1
    assert c.resumo_estatisticas()["t"] == {"chamadas": 2, "ok": 1, "falhas": 0, "cache": 1,
                                            "ms": c.estatisticas["t"]["ms"]}


@pytest.mark.parametrize("resposta", ["isto não é json", {"flow_id": "zzz"}, {"outro": 1}, TimeoutError("timeout"),
                                      ConnectionError("recusada")])
def test_falhas_devolvem_none(resposta):
    c = ClienteLLMFalso([resposta])
    assert c.json("s", "m", SCHEMA) is None


def test_circuit_breaker_desliga_depois_de_tres_falhas(monkeypatch):
    c = ClienteLLMFalso([TimeoutError("t")])
    for i in range(3):
        assert c.json("s", f"m{i}", SCHEMA) is None
    assert c.desligado()
    assert c.json("s", "outra", SCHEMA) is None
    assert len(c.pedidos) == 3  # desligado: nem chama
    agora = modulo.time.time()
    monkeypatch.setattr(modulo.time, "time", lambda: agora + modulo.TEMPO_DESLIGADO + 1)
    c.respostas = [{"flow_id": "b"}]
    assert c.json("s", "volta", SCHEMA) == {"flow_id": "b"}


def test_falha_isolada_nao_desliga():
    c = ClienteLLMFalso([TimeoutError("t"), TimeoutError("t"), {"flow_id": "a"}, TimeoutError("t")])
    for i in range(4):
        c.json("s", f"m{i}", SCHEMA)
    assert not c.desligado()


def test_desempate_valida_id_entre_candidatos():
    assert desempatar(ClienteLLMFalso([{"flow_id": "b", "segundo_assunto": "a"}]), "x", FLUXOS) == ("b", "a")
    assert desempatar(ClienteLLMFalso([{"flow_id": "nenhum", "segundo_assunto": "nenhum"}]), "x", FLUXOS) == (None, None)
    # id fora da lista -> o schema recusa -> None (segue sem LLM)
    assert desempatar(ClienteLLMFalso([{"flow_id": "inventado", "segundo_assunto": "nenhum"}]), "x", FLUXOS) is None
    assert desempatar(ClienteLLMFalso([TimeoutError()]), "x", FLUXOS) is None
    assert desempatar(None, "x", FLUXOS) is None


def test_validar_schema():
    s = {"type": "object", "required": ["x"], "properties": {"x": {"type": ["string", "null"], "maxLength": 3}}}
    assert validar_schema({"x": None}, s) is None
    assert validar_schema({"x": "abcd"}, s)
    assert validar_schema({"x": 1}, s)
    assert validar_schema({}, s)


def test_obter_cliente_respeita_llm_ativo(monkeypatch):
    definir_cliente(None)
    monkeypatch.setenv("LLM_ATIVO", "0")
    assert obter_cliente() is None
    monkeypatch.setenv("LLM_ATIVO", "1")
    assert obter_cliente() is not None
    falso = ClienteLLMFalso([{}])
    definir_cliente(falso)
    assert obter_cliente() is falso
    definir_cliente(None)


def test_dados_sensiveis_nao_vao_para_o_llm():
    t = limpar_para_llm("meu email é ana.souza@empresa.com, token xoxb-123-abc e <https://x.com/a?k=1|link> <@U1>")
    assert "@empresa" not in t and "xoxb" not in t and "https" not in t and "<@U1>" not in t


def test_prompt_nao_vai_para_o_log(caplog):
    caplog.set_level("INFO")
    c = ClienteLLMFalso([{"flow_id": "a"}])
    c.json("SISTEMA-SECRETO", "MENSAGEM-DO-USUARIO", SCHEMA, uso="t")
    assert "SECRETO" not in caplog.text and "MENSAGEM-DO-USUARIO" not in caplog.text
    assert json.dumps(SCHEMA) not in caplog.text


def test_resumo_periodico_no_log(monkeypatch, caplog):
    caplog.set_level("INFO")
    c = ClienteLLMFalso([{"flow_id": "a"}, TimeoutError("t")])
    c.json("s", "m1", SCHEMA, uso="desempate")
    assert "llm resumo" not in caplog.text
    agora = modulo.time.time()
    monkeypatch.setattr(modulo.time, "time", lambda: agora + modulo.INTERVALO_RESUMO + 1)
    c.json("s", "m2", SCHEMA, uso="desempate")
    assert "llm resumo uso=desempate chamadas=2 ok=1 falhas=1 cache=0 fallback=50%" in caplog.text


def test_pede_sem_modo_de_pensar_e_aceita_cliente_antigo():
    from helpjira.llm.cliente import ClienteLLM

    class Resposta:
        class message:
            content = '{"flow_id": "a"}'

    chamadas = []

    class OllamaAntigo:
        def chat(self, **kw):
            chamadas.append(kw)
            if "think" in kw:
                raise TypeError("unexpected keyword argument 'think'")
            return Resposta

    c = ClienteLLM(host="x", modelo="m", timeout=1)
    c._ollama = OllamaAntigo()
    assert c.json("s", "u", SCHEMA) == {"flow_id": "a"}
    assert "think" in chamadas[0] and "think" not in chamadas[1]
    assert c._sem_pensar is False


def test_checagem_de_conexao_nao_muda_o_timeout_das_chamadas(monkeypatch):
    import sys
    import types

    from helpjira.llm.cliente import ClienteLLM

    criados = []

    class ClientFalso:
        def __init__(self, host, timeout):
            criados.append(timeout)

        def list(self):
            return []

    monkeypatch.setitem(sys.modules, "ollama", types.SimpleNamespace(Client=ClientFalso))
    c = ClienteLLM(host="x", modelo="m", timeout=60)
    assert c.verificar_conexao()
    assert c._ollama is None  # o cliente das chamadas será criado com timeout 60
    assert criados == [5]


def test_benchmark_pode_desligar_o_desligamento_automatico():
    c = ClienteLLMFalso([TimeoutError("t")])
    c.falhas_para_desligar = None
    for i in range(5):
        c.json("s", f"m{i}", SCHEMA)
    assert not c.desligado() and len(c.pedidos) == 5
