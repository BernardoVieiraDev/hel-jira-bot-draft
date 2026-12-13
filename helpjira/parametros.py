"""
Configuração das automações e parâmetros.

- automacao_do_fluxo / modo_da_automacao / parametros_da_automacao: leem o bloco
  "automacao" de um fluxo do fluxos.json.
- validar_config_automacao: confere esse bloco ao carregar o fluxos.json.
- extrair_parametros: acha os valores na mensagem (card, regex, data, opções).
- validar_parametros: confere e padroniza (obrigatório, formato, projeto do card...).
Não fala com o Slack nem com o Jira.
"""
import datetime
import re

from helpjira.texto import normalizar

TIPOS_PARAMETRO = {"card", "texto", "texto_longo", "numero", "opcoes", "data"}

# Nomes que o bot já usa no corpo do webhook: um parâmetro não pode ter esses nomes.
NOMES_RESERVADOS = {
    "issues", "cards", "mensagem", "usuario", "canal", "fluxo", "parametros",
    "usuario_email", "usuario_nome", "usuario_jira", "aprovado_por",
}

_RE_NOME_PARAM = re.compile(r"^[a-z_][a-z0-9_]*$")
_RE_CARD = re.compile(r"\b([A-Za-z][A-Za-z0-9]{1,9}-\d+)\b")   # SD-4410, IAC-2231...
_RE_CARD_EXATO = re.compile(r"^[A-Z][A-Z0-9]{1,9}-\d+$")
_RE_DATA_BR = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")    # 25/12/2026
_RE_DATA_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")          # 2026-12-25 (formulário)

MODOS = ("automatico", "perguntar", "admin")


def extrair_cards(texto):
    """Devolve as chaves de card encontradas na mensagem, em maiúsculas e sem repetição."""
    cards = []
    for c in _RE_CARD.findall(texto or ""):
        c = c.upper()
        if c not in cards:
            cards.append(c)
    return cards


def automacao_do_fluxo(fluxo):
    """Devolve a configuração de automação do fluxo, ou None se ele não tiver uma (ou estiver sem URL)."""
    if not fluxo:
        return None
    auto = fluxo.get("automacao")
    if not auto or not str(auto.get("webhook_url", "")).strip():
        return None
    return auto


def parametros_da_automacao(auto):
    """Lista de parâmetros que a automação pede. Sem "parametros", vale o comportamento antigo."""
    if not auto:
        return []
    if "parametros" in auto:
        return auto["parametros"]
    if auto.get("precisa_card", True):
        return [{"nome": "card", "rotulo": "Chave do card", "tipo": "card"}]
    return []


def modo_da_automacao(auto):
    """
    Como a automação roda:
      automatico -> roda direto, sem perguntar;
      perguntar  -> a pessoa que pediu confirma com um botão;
      admin      -> vai para o canal de administradores e só um admin aprova.
    Sem "modo", vale o antigo "confirmar" (true = perguntar, false = automatico).
    """
    if not auto:
        return "perguntar"
    if auto.get("modo"):
        return auto["modo"]
    return "perguntar" if auto.get("confirmar", True) else "automatico"


def validar_config_automacao(fluxo):
    """Confere o bloco "automacao" de um fluxo. Levanta ValueError com mensagem clara."""
    auto = fluxo.get("automacao")
    if auto is None:
        return
    onde = f"fluxo {fluxo['id']}"
    if not isinstance(auto, dict):
        raise ValueError(f"{onde}: \"automacao\" deve ser um objeto {{ ... }}")
    if auto.get("modo") is not None and auto["modo"] not in MODOS:
        raise ValueError(f"{onde}: \"modo\" inválido ({auto['modo']}); use {', '.join(MODOS)}")
    params = auto.get("parametros", [])
    if not isinstance(params, list):
        raise ValueError(f"{onde}: \"parametros\" deve ser uma lista [ ... ]")
    nomes = set()
    for p in params:
        nome = p.get("nome", "") if isinstance(p, dict) else ""
        if not _RE_NOME_PARAM.match(nome):
            raise ValueError(f"{onde}: parâmetro com nome inválido ({nome!r}); use letras minúsculas, números e _")
        if nome in NOMES_RESERVADOS:
            raise ValueError(f"{onde}: o nome de parâmetro {nome!r} é reservado pelo bot")
        if nome in nomes:
            raise ValueError(f"{onde}: parâmetro repetido: {nome}")
        nomes.add(nome)
        tipo = p.get("tipo", "texto")
        if tipo not in TIPOS_PARAMETRO:
            raise ValueError(f"{onde}: parâmetro {nome} com tipo inválido ({tipo}); use {', '.join(sorted(TIPOS_PARAMETRO))}")
        if tipo == "opcoes" and not p.get("opcoes"):
            raise ValueError(f"{onde}: parâmetro {nome} é do tipo opcoes, mas não tem a lista \"opcoes\"")
        if p.get("regex"):
            try:
                re.compile(p["regex"])
            except re.error as e:
                raise ValueError(f"{onde}: regex inválida no parâmetro {nome}: {e}")


def extrair_parametros(auto, texto):
    """
    Procura na mensagem o valor de cada parâmetro da automação.
    Devolve {nome: valor} com texto bruto ("" quando não achou); a validação vem depois.
    """
    texto = texto or ""
    cards = extrair_cards(texto)
    usados = set()  # para dois parâmetros de card não pegarem a mesma chave
    valores = {}
    for p in parametros_da_automacao(auto):
        tipo = p.get("tipo", "texto")
        valor = ""
        if p.get("regex"):
            m = re.search(p["regex"], texto, re.IGNORECASE)
            if m:
                valor = m.group(1) if m.groups() else m.group(0)
        elif tipo == "card":
            projetos = {x.upper() for x in p.get("projetos", [])}
            livres = [c for c in cards if c not in usados]
            certos = [c for c in livres if not projetos or c.split("-")[0] in projetos]
            # Sem card do projeto certo, usa o primeiro que houver: a validação
            # mostra "precisa ser do projeto X" em vez de "campo obrigatório".
            escolhido = (certos or livres or [""])[0]
            if escolhido:
                valor = escolhido
                usados.add(escolhido)
        elif tipo == "data":
            m = _RE_DATA_BR.search(texto)
            if m:
                valor = m.group(0)
        elif tipo == "opcoes":
            texto_norm = normalizar(texto)
            for op in p["opcoes"]:
                if re.search(r"\b" + re.escape(normalizar(op)) + r"\b", texto_norm):
                    valor = op
                    break
        if not valor and p.get("padrao") is not None:
            valor = str(p["padrao"])
        valores[p["nome"]] = (valor or "").strip()
    return valores


def validar_parametro(p, valor):
    """Confere e padroniza um valor. Devolve (valor_padronizado, mensagem_de_erro_ou_None)."""
    v = (valor or "").strip()
    if not v:
        return "", ("Campo obrigatório." if p.get("obrigatorio", True) else None)

    tipo = p.get("tipo", "texto")
    if tipo == "card":
        v = v.upper()
        if not _RE_CARD_EXATO.match(v):
            return v, "Use o formato PROJETO-123 (ex.: SD-1234)."
        projetos = [x.upper() for x in p.get("projetos", [])]
        if projetos and v.split("-")[0] not in projetos:
            return v, f"O card precisa ser do projeto {' ou '.join(projetos)}."
    elif tipo == "numero":
        try:
            float(v.replace(",", "."))
        except ValueError:
            return v, "Digite só números."
    elif tipo == "opcoes":
        por_nome = {normalizar(op): op for op in p["opcoes"]}
        if normalizar(v) not in por_nome:
            return v, "Escolha uma das opções: " + ", ".join(p["opcoes"]) + "."
        v = por_nome[normalizar(v)]
    elif tipo == "data":
        m_iso, m_br = _RE_DATA_ISO.match(v), _RE_DATA_BR.fullmatch(v)
        try:
            if m_iso:
                d = datetime.date(int(m_iso[1]), int(m_iso[2]), int(m_iso[3]))
            elif m_br:
                d = datetime.date(int(m_br[3]), int(m_br[2]), int(m_br[1]))
            else:
                raise ValueError
        except ValueError:
            return v, "Use uma data válida no formato dd/mm/aaaa."
        v = d.isoformat()  # o Jira entende AAAA-MM-DD
    return v, None


def validar_parametros(auto, valores):
    """Valida todos os parâmetros. Devolve (valores_padronizados, {nome: erro})."""
    finais, erros = {}, {}
    for p in parametros_da_automacao(auto):
        v, erro = validar_parametro(p, valores.get(p["nome"], ""))
        finais[p["nome"]] = v
        if erro:
            erros[p["nome"]] = erro
    return finais, erros
