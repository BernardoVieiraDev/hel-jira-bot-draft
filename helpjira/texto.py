"""
Normalização de texto: usada pelo classificador e pelos parâmetros (opções).
"""
import re
import unicodedata

# Padrões da formatação do Slack.
_RE_MENCAO = re.compile(r"<[@#!][^>]*>")          # <@U123>, <#C123|canal>, <!here>
_RE_LINK_COM_TEXTO = re.compile(r"<[^>|]+\|([^>]*)>")  # <http://...|texto> -> texto
_RE_LINK_SEM_TEXTO = re.compile(r"<[^>]*>")       # <http://...> -> removido
_RE_EMOJI = re.compile(r":[a-z0-9_+\-]+:")        # :smile:, :+1:
_RE_ESPACOS = re.compile(r"\s+")


def normalizar(texto):
    """Normaliza mensagem, palavra-chave ou exemplo para comparação."""
    if not texto:
        return ""
    # 1. Minúsculas.
    texto = texto.lower()
    # 2. Remove acentos (decompõe e descarta caracteres combinantes).
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    # 3. Remove formatação do Slack: menções, links (mantendo o texto visível) e emojis.
    texto = _RE_MENCAO.sub(" ", texto)
    texto = _RE_LINK_COM_TEXTO.sub(r" \1 ", texto)
    texto = _RE_LINK_SEM_TEXTO.sub(" ", texto)
    texto = _RE_EMOJI.sub(" ", texto)
    # 4. Mantém só letras, números, espaços e hífen (o hífen é necessário para "iac-", "gbd-" etc.).
    texto = "".join(c if (c.isalnum() or c.isspace() or c == "-") else " " for c in texto)
    # 5. Colapsa espaços e remove das pontas.
    return _RE_ESPACOS.sub(" ", texto).strip()
