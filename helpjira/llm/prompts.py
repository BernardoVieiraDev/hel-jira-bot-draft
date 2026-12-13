"""
Todos os prompts e schemas de LLM num lugar só.

Regras de dados (mesmo com o Ollama local): mandar só o necessário (a mensagem e os
candidatos), nunca segredos, tokens ou e-mails — `limpar_para_llm()` mascara esses trechos.
"""
import re

LIMITE_MENSAGEM = 1500  # caracteres da mensagem enviados ao LLM

_RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_RE_SLACK_TOKEN = re.compile(r"\bx(?:ox[abposr]|app)-[\w-]+", re.IGNORECASE)
_RE_LINK = re.compile(r"<?https?://[^\s>|]+(\|[^>]*)?>?")
_RE_SEGREDO = re.compile(r"\b(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{24,}\b")
_RE_MENCAO = re.compile(r"<[@#!][^>]*>")


def limpar_para_llm(texto):
    """Mascara e-mails, tokens, links e menções; corta mensagens muito longas."""
    t = texto or ""
    t = _RE_SLACK_TOKEN.sub("[token]", t)
    t = _RE_EMAIL.sub("[email]", t)
    t = _RE_LINK.sub("[link]", t)
    t = _RE_MENCAO.sub("[pessoa]", t)
    t = _RE_SEGREDO.sub("[token]", t)
    return t.strip()[:LIMITE_MENSAGEM]


def descrever_topicos(fluxos):
    linhas = []
    for f in fluxos:
        desc = f.get("descricao") or ""
        linhas.append(f"- {f['id']}: {f['titulo']}" + (f" — {desc}" if desc else ""))
    return "\n".join(linhas)


NENHUM = "nenhum"

# ---------------------------------------------------------------------------
# Classificação só-LLM (comparação no benchmark)
# ---------------------------------------------------------------------------
SISTEMA_CLASSIFICAR = (
    "Você classifica mensagens de um canal de suporte de TI (Jira, acessos, mudanças, incidentes, "
    "governança) em um dos tópicos listados. Responda só com JSON. Use \"nenhum\" quando a mensagem "
    "não for sobre nenhum dos tópicos (conversa, agradecimento, assunto de RH, facilities etc.). "
    "Se a mensagem tiver um segundo pedido diferente, indique-o em segundo_assunto; senão \"nenhum\"."
)


def usuario_classificar(texto, fluxos):
    return f"Tópicos:\n{descrever_topicos(fluxos)}\n\nMensagem:\n\"\"\"{limpar_para_llm(texto)}\"\"\""


def schema_classificar(ids):
    opcoes = list(ids) + [NENHUM]
    return {
        "type": "object",
        "properties": {
            "flow_id": {"type": "string", "enum": opcoes},
            "confianca": {"type": "string", "enum": ["alta", "media", "baixa"]},
            "segundo_assunto": {"type": "string", "enum": opcoes},
        },
        "required": ["flow_id", "confianca", "segundo_assunto"],
    }


# ---------------------------------------------------------------------------
# U1 — desempate entre os top-4 candidatos
# ---------------------------------------------------------------------------
SISTEMA_DESEMPATE = (
    "Você ajuda um bot de suporte de TI a escolher o assunto de uma mensagem. Escolha, entre os "
    "candidatos listados, o que melhor descreve o pedido principal da mensagem. Se nenhum "
    "candidato servir, responda \"nenhum\". Se a mensagem tiver um segundo pedido claramente "
    "diferente que também esteja na lista, indique-o em segundo_assunto; senão \"nenhum\". "
    "Responda só com JSON."
)


def usuario_desempate(texto, candidatos):
    return f"Candidatos:\n{descrever_topicos(candidatos)}\n\nMensagem:\n\"\"\"{limpar_para_llm(texto)}\"\"\""


def schema_desempate(ids):
    opcoes = list(ids) + [NENHUM]
    return {
        "type": "object",
        "properties": {
            "flow_id": {"type": "string", "enum": opcoes},
            "segundo_assunto": {"type": "string", "enum": opcoes},
        },
        "required": ["flow_id", "segundo_assunto"],
    }


# ---------------------------------------------------------------------------
# U2 — extração de parâmetros faltantes
# ---------------------------------------------------------------------------
SISTEMA_EXTRACAO = (
    "Você extrai dados de uma mensagem de suporte. Preencha só os campos pedidos, usando apenas o "
    "que está escrito na mensagem (números por extenso viram dígitos; datas no formato dd/mm/aaaa; "
    "chave de card no formato PROJETO-123). Se o dado não estiver na mensagem, use null. Nunca "
    "invente valores. Responda só com JSON."
)


def usuario_extracao(texto, parametros):
    linhas = []
    for p in parametros:
        extra = f" (opções: {', '.join(p['opcoes'])})" if p.get("opcoes") else ""
        linhas.append(f"- {p['nome']}: {p.get('rotulo') or p['nome']}, tipo {p.get('tipo', 'texto')}{extra}")
    return f"Campos:\n" + "\n".join(linhas) + f"\n\nMensagem:\n\"\"\"{limpar_para_llm(texto)}\"\"\""


def schema_extracao(parametros):
    return {
        "type": "object",
        "properties": {p["nome"]: {"type": ["string", "null"]} for p in parametros},
        "required": [p["nome"] for p in parametros],
    }


# ---------------------------------------------------------------------------
# U3 — mensagem com dois pedidos
# ---------------------------------------------------------------------------
SISTEMA_DOIS_PEDIDOS = (
    "Uma mensagem de suporte pode conter dois pedidos diferentes. Diga se a mensagem realmente pede "
    "as duas coisas descritas (A e B). Se sim, copie da mensagem o trecho curto (até 100 caracteres) "
    "de cada pedido. Responda só com JSON."
)


def usuario_dois_pedidos(texto, fluxo_a, fluxo_b):
    return (f"A: {fluxo_a['titulo']}\nB: {fluxo_b['titulo']}\n\n"
            f"Mensagem:\n\"\"\"{limpar_para_llm(texto)}\"\"\"")


SCHEMA_DOIS_PEDIDOS = {
    "type": "object",
    "properties": {
        "dois_pedidos": {"type": "boolean"},
        "trecho_a": {"type": "string", "maxLength": 200},
        "trecho_b": {"type": "string", "maxLength": 200},
    },
    "required": ["dois_pedidos", "trecho_a", "trecho_b"],
}

# ---------------------------------------------------------------------------
# U4 — resumo para o admin
# ---------------------------------------------------------------------------
SISTEMA_RESUMO = (
    "Resuma em uma linha curta uma mensagem longa enviada a um canal de suporte de TI, para um "
    "administrador que precisa aprovar o pedido. Diga também qual é o pedido principal. Não invente "
    "nada que não esteja na mensagem. Responda só com JSON."
)


def usuario_resumo(texto):
    return f"Mensagem:\n\"\"\"{limpar_para_llm(texto)}\"\"\""


SCHEMA_RESUMO = {
    "type": "object",
    "properties": {
        "resumo": {"type": "string", "maxLength": 200},
        "pedido": {"type": "string", "maxLength": 120},
    },
    "required": ["resumo", "pedido"],
}

# ---------------------------------------------------------------------------
# Ferramentas offline (fora do bot; saída sempre para revisão humana)
# ---------------------------------------------------------------------------
SISTEMA_SUGERIR_EXEMPLOS = (
    "Você escreve mensagens realistas que usuários de uma empresa mandariam num canal de suporte de "
    "TI no Slack, em português do Brasil, sobre um tópico dado. Varie o comprimento (3 a 40 palavras), "
    "o registro (formal, informal, gírias como \"vc\", \"pfv\"), inclua alguns erros de digitação, "
    "termos em inglês e chaves de card como SD-1234. Não repita frases. Responda só com JSON."
)


def usuario_sugerir_exemplos(fluxo, n, outros):
    return (f"Tópico: {fluxo['titulo']}\nDescrição: {fluxo.get('descricao', '')}\n"
            f"Exemplos atuais (não repita):\n" + "\n".join(f"- {e}" for e in fluxo["exemplos"][:30]) +
            f"\n\nTópicos vizinhos (não confundir):\n{descrever_topicos(outros)}\n\nGere {n} frases novas.")


def schema_sugerir_exemplos(n):
    return {"type": "object", "properties": {"exemplos": {"type": "array", "items": {"type": "string"},
                                                          "maxItems": n}},
            "required": ["exemplos"]}


SISTEMA_RASCUNHO_FLUXO = (
    "Você cria o rascunho de um tópico para um bot de suporte de TI no Slack, em português do Brasil. "
    "Gere: id (snake_case, sem acentos), titulo, descricao (1 a 2 frases), palavras (3 a 8 termos "
    "específicos, sem acentos, que não sirvam para outros tópicos), exemplos (20 mensagens variadas) "
    "e resposta (2 a 4 frases dizendo o que fazer e o que informar, sem prometer prazos). "
    "Responda só com JSON."
)

SCHEMA_RASCUNHO_FLUXO = {
    "type": "object",
    "properties": {
        "id": {"type": "string"}, "titulo": {"type": "string"}, "descricao": {"type": "string"},
        "palavras": {"type": "array", "items": {"type": "string"}},
        "exemplos": {"type": "array", "items": {"type": "string"}},
        "resposta": {"type": "string"},
    },
    "required": ["id", "titulo", "descricao", "palavras", "exemplos", "resposta"],
}
