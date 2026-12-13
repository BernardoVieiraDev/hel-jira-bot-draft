"""
Pedidos pendentes: esperando quem pediu (confirmar/preencher) ou um admin (aprovar).

Ficam só na memória; o botão do Slack leva apenas o id curto do pedido.
Se o bot reiniciar, os pedidos pendentes se perdem e a pessoa precisa pedir de novo.
retirar_pendente() só entrega o pedido uma vez: é isso que evita disparo duplo.
"""
import threading
import time
import uuid

from helpjira import config

_pendentes = {}
_trava_pendentes = threading.Lock()


def criar_pendente(dados):
    agora = time.time()
    with _trava_pendentes:
        for pid in [k for k, v in _pendentes.items() if agora - v["criado"] > config.VALIDADE_PEDIDO]:
            del _pendentes[pid]
        pid = uuid.uuid4().hex[:16]
        _pendentes[pid] = {**dados, "criado": agora}
    return pid


def obter_pendente(pid):
    with _trava_pendentes:
        return _pendentes.get(pid)


def retirar_pendente(pid):
    """Remove e devolve o pedido. Só a primeira chamada recebe o pedido (evita disparo duplo)."""
    with _trava_pendentes:
        return _pendentes.pop(pid, None)
