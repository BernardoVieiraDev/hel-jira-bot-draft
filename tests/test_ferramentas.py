"""Ferramentas offline com LLM falso: gravam só em dados/revisao/ (aqui, numa pasta temporária)."""
import csv
import datetime

import pytest

from helpjira import config
from helpjira.ferramentas import _comum, exportar_duvidosas, rascunho_fluxo, sugerir_exemplos
from helpjira.fluxos import carregar_fluxos
from helpjira.llm.cliente import ClienteLLMFalso


@pytest.fixture(autouse=True)
def pasta_revisao(tmp_path, monkeypatch):
    monkeypatch.setattr(_comum, "PASTA_REVISAO", str(tmp_path / "revisao"))
    monkeypatch.setattr(exportar_duvidosas, "PASTA_REVISAO", str(tmp_path / "revisao"))
    return tmp_path


def test_sugerir_exemplos_descarta_parecidas():
    fluxos = carregar_fluxos(config.caminho_do_projeto("config/fluxos_itsm.json"))
    existente = fluxos[0]["exemplos"][0]
    c = ClienteLLMFalso([{"exemplos": [existente, "frase totalmente nova sobre pedir perfil no sistema X"]}])
    r = sugerir_exemplos.sugerir(fluxos, fluxos[0]["id"], 2, cliente=c)
    assert r["sugestoes"] == ["frase totalmente nova sobre pedir perfil no sistema X"]
    assert r["descartadas"][0]["motivo"] == "parecida com um exemplo atual"


def test_rascunho_fluxo():
    c = ClienteLLMFalso([{"id": "Backup Restore", "titulo": "Restaurar backup", "descricao": "d", "palavras": ["backup"],
                          "exemplos": ["preciso restaurar um arquivo"], "resposta": "r"}])
    r = rascunho_fluxo.rascunhar("pedidos de restauração de backup", cliente=c)
    assert r["fluxo"]["id"] == "backup_restore" and r["gerado_por_llm"]


def test_exportar_duvidosas(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ARQUIVO_FLUXOS", config.ARQUIVO_FLUXOS_PADRAO)
    log = tmp_path / "bot.log"
    hoje = datetime.datetime(2026, 12, 13, 10, 0, 0)
    log.write_text(
        "2026-12-13 09:00:00,001 INFO helpjira.slack.app: canal=C1 usuario=U1 msg='bom dia' fluxo=Nenhuma das opções "
        "etapa=nenhuma detalhe='x' nota=0.200 automacao=não parametros={} erros={}\n"
        "2026-12-13 09:01:00,001 INFO helpjira.slack.app: canal=C1 usuario=U1 msg='reprocessa o SD-1' fluxo=reprocessamento "
        "etapa=modelo detalhe='x' nota=0.900 automacao=perguntar parametros={} erros={} metodo=hibrido confianca=0.900 "
        "candidatos=[('reprocessamento', 0.9)] usou_llm=False ms=3.0 zona=alta\n"
        "2026-12-13 09:02:00,001 INFO helpjira.slack.app: canal=C1 usuario=U1 msg=\"quero o 'x'\" fluxo=sla_prazo "
        "etapa=llm detalhe='x' nota=0.700 automacao=não parametros={} erros={} metodo=hibrido confianca=0.700 "
        "candidatos=[('sla_prazo', 0.7)] usou_llm=True ms=900.0 zona=cinzenta\n"
        "2026-11-01 09:00:00,001 INFO helpjira.slack.app: canal=C1 usuario=U1 msg='antiga' fluxo=Nenhuma das opções "
        "etapa=nenhuma detalhe='x' nota=0.200 automacao=não parametros={} erros={}\n",
        encoding="utf-8")
    c = ClienteLLMFalso([{"flow_id": "reprocessamento", "confianca": "media", "segundo_assunto": "nenhum"}])
    caminho, n = exportar_duvidosas.exportar(7, 0.5, True, [str(log)], c, agora=hoje)
    assert n == 2
    with open(caminho, encoding="utf-8-sig") as arq:
        linhas = list(csv.DictReader(arq))
    assert [l["mensagem"] for l in linhas] == ["bom dia", "quero o 'x'"]
    assert linhas[1]["zona"] == "cinzenta" and linhas[0]["rotulo_sugerido"] == "reprocessamento"
    assert all(l["rotulo_correto"] == "" for l in linhas)
