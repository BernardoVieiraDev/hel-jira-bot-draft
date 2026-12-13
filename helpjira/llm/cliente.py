"""
Cliente do LLM local (Ollama), com as proteções que todo uso precisa:

- saída estruturada sempre (format=<JSON Schema>), temperature 0, validada aqui contra o schema;
- timeout (LLM_TIMEOUT); erro de conexão, timeout ou JSON inválido -> devolve None e loga
  WARNING (quem chamou segue o caminho sem LLM);
- circuit breaker: 3 falhas seguidas -> desliga sozinho por 5 minutos;
- cache LRU de 500 entradas por (prompt, mensagem);
- contadores por uso (chamadas, ok, falhas, cache, tempo); a cada 10 minutos de uso, uma linha
  "llm resumo uso=... chamadas=... fallback=...% ms_medio=..." no log; o log NÃO leva o prompt.

`obter_cliente()` devolve o cliente se LLM_ATIVO=1 (senão None). Nos testes, use
`definir_cliente(ClienteLLMFalso(...))`.
"""
import json
import logging
import threading
import time
from collections import OrderedDict, defaultdict

from helpjira import config

log = logging.getLogger(__name__)

FALHAS_PARA_DESLIGAR = 3
TEMPO_DESLIGADO = 5 * 60  # segundos
TAMANHO_CACHE = 500
INTERVALO_RESUMO = 10 * 60  # segundos entre as linhas "llm resumo" no log


class ErroLLM(Exception):
    """Resposta do LLM inválida (não é JSON ou não segue o schema)."""


# ---------------------------------------------------------------------------
# Validação mínima de JSON Schema (o suficiente para os schemas deste projeto)
# ---------------------------------------------------------------------------
_TIPOS = {
    "string": str, "boolean": bool, "object": dict, "array": list, "null": type(None),
    "integer": int, "number": (int, float),
}


def validar_schema(dado, schema, caminho="$"):
    """Devolve None se `dado` segue o schema; senão, uma mensagem curta com o problema."""
    tipos = schema.get("type")
    if tipos is not None:
        tipos = tipos if isinstance(tipos, list) else [tipos]
        ok = any(isinstance(dado, _TIPOS[t]) and not (t in ("integer", "number") and isinstance(dado, bool))
                 for t in tipos)
        if not ok:
            return f"{caminho}: tipo inválido"
    if "enum" in schema and dado not in schema["enum"]:
        return f"{caminho}: valor fora da lista"
    if isinstance(dado, str) and "maxLength" in schema and len(dado) > schema["maxLength"]:
        return f"{caminho}: texto longo demais"
    if isinstance(dado, dict):
        for campo in schema.get("required", []):
            if campo not in dado:
                return f"{caminho}.{campo}: faltando"
        for campo, sub in schema.get("properties", {}).items():
            if campo in dado:
                erro = validar_schema(dado[campo], sub, f"{caminho}.{campo}")
                if erro:
                    return erro
    if isinstance(dado, list):
        if "maxItems" in schema and len(dado) > schema["maxItems"]:
            return f"{caminho}: itens demais"
        for i, item in enumerate(dado):
            erro = validar_schema(item, schema.get("items", {}), f"{caminho}[{i}]")
            if erro:
                return erro
    return None


# ---------------------------------------------------------------------------
# Cliente
# ---------------------------------------------------------------------------
class ClienteLLM:
    def __init__(self, host=None, modelo=None, timeout=None):
        cfg = config.config_llm()
        self.host = host or cfg["host"]
        self.modelo = modelo or cfg["modelo"]
        self.timeout = timeout if timeout is not None else cfg["timeout"]
        self._ollama = None
        self._sem_pensar = None  # None = ainda não sabe se o modelo aceita think=False
        self._trava = threading.Lock()
        self._cache = OrderedDict()
        self.falhas_seguidas = 0
        self.desligado_ate = 0.0
        self.falhas_para_desligar = FALHAS_PARA_DESLIGAR  # None = nunca desliga (benchmark)
        self.estatisticas = defaultdict(lambda: {"chamadas": 0, "ok": 0, "falhas": 0, "cache": 0, "ms": 0.0})
        self._ultimo_resumo = time.time()

    # -- chamada real (trocada no cliente falso) -----------------------------
    def _chamar(self, sistema, usuario, schema):
        if self._ollama is None:
            from ollama import Client  # importado só aqui: o bot funciona sem o pacote

            self._ollama = Client(host=self.host, timeout=self.timeout)
        args = dict(
            model=self.modelo,
            messages=[{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
            format=schema, options={"temperature": 0},
        )
        # Modelos com "modo de pensar" (ex.: gemma4) ficam bem mais lentos com ele ligado:
        # pedimos sem. Clientes/modelos que não aceitam o parâmetro seguem sem ele.
        if self._sem_pensar is not False:
            try:
                r = self._ollama.chat(think=False, **args)
                self._sem_pensar = True
                return r.message.content
            except TypeError:
                self._sem_pensar = False
            except Exception as e:
                if "think" not in str(e).lower():
                    raise
                self._sem_pensar = False
        r = self._ollama.chat(**args)
        return r.message.content

    def verificar_conexao(self):
        """True se o servidor do Ollama responde (usado pelo benchmark e pelos testes reais).
        Usa um cliente só para a checagem (timeout curto), sem afetar o das chamadas."""
        try:
            from ollama import Client

            Client(host=self.host, timeout=5).list()
            return True
        except Exception:
            return False

    def aquecer(self):
        """Carrega o modelo na memória (a 1ª chamada é a mais lenta). Devolve os ms ou None."""
        inicio = time.perf_counter()
        try:
            self._chamar("Responda só com JSON.", "Diga ok.",
                         {"type": "object", "properties": {"ok": {"type": "string"}}, "required": ["ok"]})
        except Exception as e:
            log.warning("llm aquecimento falhou (%s)", type(e).__name__)
            return None
        return (time.perf_counter() - inicio) * 1000

    # -- interface -------------------------------------------------------------
    def desligado(self):
        return time.time() < self.desligado_ate

    def json(self, sistema, usuario, schema, uso="geral"):
        """Pede uma resposta JSON que siga `schema`. Devolve o dict, ou None se algo falhar."""
        try:
            return self._json(sistema, usuario, schema, uso)
        finally:
            if time.time() - self._ultimo_resumo >= INTERVALO_RESUMO:
                self.registrar_resumo()

    def registrar_resumo(self):
        """Uma linha de log por uso: chamadas, ok, falhas, cache, % de fallback e tempo médio."""
        self._ultimo_resumo = time.time()
        for uso, e in sorted(self.estatisticas.items()):
            feitas = e["ok"] + e["falhas"]
            log.info("llm resumo uso=%s chamadas=%d ok=%d falhas=%d cache=%d fallback=%.0f%% ms_medio=%.0f",
                     uso, e["chamadas"], e["ok"], e["falhas"], e["cache"],
                     100 * e["falhas"] / e["chamadas"] if e["chamadas"] else 0.0,
                     e["ms"] / feitas if feitas else 0.0)

    def _json(self, sistema, usuario, schema, uso):
        est = self.estatisticas[uso]
        est["chamadas"] += 1
        if self.desligado():
            est["falhas"] += 1
            log.warning("llm uso=%s ignorado: cliente desligado após falhas seguidas", uso)
            return None
        chave = (sistema, usuario.strip(), json.dumps(schema, sort_keys=True))
        with self._trava:
            if chave in self._cache:
                self._cache.move_to_end(chave)
                est["cache"] += 1
                return json.loads(json.dumps(self._cache[chave]))  # cópia
        inicio = time.perf_counter()
        try:
            texto = self._chamar(sistema, usuario, schema)
            try:
                dados = json.loads(texto)
            except (TypeError, ValueError):
                raise ErroLLM("resposta não é JSON")
            erro = validar_schema(dados, schema)
            if erro:
                raise ErroLLM(erro)
        except Exception as e:
            ms = (time.perf_counter() - inicio) * 1000
            est["falhas"] += 1
            est["ms"] += ms
            self.falhas_seguidas += 1
            log.warning("llm uso=%s falhou (%s) em %.0f ms; seguindo sem LLM", uso, type(e).__name__, ms)
            if self.falhas_para_desligar and self.falhas_seguidas >= self.falhas_para_desligar:
                self.desligado_ate = time.time() + TEMPO_DESLIGADO
                self.falhas_seguidas = 0
                log.warning("llm desligado por %d min depois de %d falhas seguidas",
                            TEMPO_DESLIGADO // 60, self.falhas_para_desligar)
            return None
        ms = (time.perf_counter() - inicio) * 1000
        est["ok"] += 1
        est["ms"] += ms
        self.falhas_seguidas = 0
        with self._trava:
            self._cache[chave] = dados
            while len(self._cache) > TAMANHO_CACHE:
                self._cache.popitem(last=False)
        log.info("llm uso=%s ok em %.0f ms", uso, ms)
        return json.loads(json.dumps(dados))

    def resumo_estatisticas(self):
        return {uso: dict(v) for uso, v in self.estatisticas.items()}


class ClienteLLMFalso(ClienteLLM):
    """
    Cliente para testes, sem Ollama. `respostas` pode ser:
      - uma função (sistema, usuario, schema) -> dict | str | Exception;
      - uma lista, consumida em ordem (o último item se repete).
    Um Exception (instância) é levantado, simulando timeout/erro de conexão.
    """

    def __init__(self, respostas, **kw):
        super().__init__(host="falso", modelo="falso", timeout=kw.get("timeout", 1))
        self.respostas = respostas
        self.pedidos = []  # (sistema, usuario, schema)

    def _chamar(self, sistema, usuario, schema):
        self.pedidos.append((sistema, usuario, schema))
        if callable(self.respostas):
            r = self.respostas(sistema, usuario, schema)
        else:
            i = min(len(self.pedidos) - 1, len(self.respostas) - 1)
            r = self.respostas[i]
        if isinstance(r, BaseException):
            raise r
        return r if isinstance(r, str) else json.dumps(r)

    def verificar_conexao(self):
        return True


# ---------------------------------------------------------------------------
# Cliente do bot
# ---------------------------------------------------------------------------
_cliente = {"obj": None, "cfg": None, "forcado": None}


def definir_cliente(cliente):
    """Força um cliente (testes). None volta ao normal (LLM_ATIVO decide)."""
    _cliente["forcado"] = cliente


def obter_cliente():
    """Cliente do bot, ou None se LLM_ATIVO não for 1."""
    if _cliente["forcado"] is not None:
        return _cliente["forcado"]
    cfg = config.config_llm()
    if not cfg["ativo"]:
        return None
    if _cliente["obj"] is None or _cliente["cfg"] != cfg:
        _cliente.update(obj=ClienteLLM(cfg["host"], cfg["modelo"], cfg["timeout"]), cfg=cfg)
    return _cliente["obj"]
