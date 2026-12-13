"""
Pré-processamento comum para os métodos de aprendizado de máquina (não usado pelo "atual").

1. texto.normalizar(): minúsculas, sem acentos, sem formatação do Slack.
2. Chave de card -> token do prefixo: "sd-1234" -> "card_sd" (o prefixo ajuda; o número não).
3. Números soltos -> "0".
4. Remove stopwords curtas (artigos e preposições). "nao" e "sem" ficam: mudam o sentido.
"""
import re

from helpjira.texto import normalizar

_RE_CARD = re.compile(r"\b([a-z][a-z0-9]{1,9})-\d+\b")
_RE_NUMERO = re.compile(r"\b\d+\b")

STOPWORDS = frozenset("""
a o as os um uma uns umas
de da do das dos em na no nas nos num numa nuns numas ao aos
para pra pro pras pros por pelo pela pelos pelas com
e ou
""".split())


def preprocessar(texto):
    """Texto pronto para os vetorizadores (tokens separados por espaço)."""
    t = normalizar(texto)
    t = _RE_CARD.sub(lambda m: "card_" + m.group(1), t)
    t = _RE_NUMERO.sub("0", t)
    return " ".join(p for p in t.split() if p not in STOPWORDS)


def tokens(texto):
    """Lista de tokens de palavra (usada pelo BM25)."""
    return preprocessar(texto).split()


def amostras_de_treino(fluxos):
    """
    Cada exemplo, palavra-chave, título e descrição vira uma amostra separada do tópico.
    Devolve (textos_originais, rotulos).
    """
    textos, rotulos = [], []
    for f in fluxos:
        partes = list(f["exemplos"]) + list(f["palavras"]) + [f["titulo"]]
        if f.get("descricao"):
            partes.append(f["descricao"])
        for p in partes:
            if normalizar(p):
                textos.append(p)
                rotulos.append(f["id"])
    return textos, rotulos


VISOES = ("palavras", "caracteres", "palavras+caracteres")


def criar_vetorizador(visoes="palavras+caracteres"):
    """TF-IDF de palavras (1-2 gramas) e/ou de caracteres (3-5 gramas, char_wb), unidos."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.pipeline import FeatureUnion

    if visoes not in VISOES:
        raise ValueError(f"visoes inválido: {visoes!r}; use {', '.join(VISOES)}")
    partes = []
    if "palavras" in visoes:
        partes.append(("palavras", TfidfVectorizer(
            analyzer="word", tokenizer=str.split, token_pattern=None, lowercase=False,
            ngram_range=(1, 2), sublinear_tf=True, min_df=1)))
    if "caracteres" in visoes:
        partes.append(("caracteres", TfidfVectorizer(
            analyzer="char_wb", lowercase=False, ngram_range=(3, 5), sublinear_tf=True)))
    return FeatureUnion(partes)


def regressao_logistica(C=1.0, **kw):
    """LogisticRegression com regularização C. O scikit-learn 1.10+ troca C por alpha = 1/C
    (mesmo resultado); aqui usamos o que a versão instalada aceita, sem avisos."""
    import inspect

    from sklearn.linear_model import LogisticRegression

    if "alpha" in inspect.signature(LogisticRegression).parameters:
        return LogisticRegression(alpha=1.0 / C, **kw)
    return LogisticRegression(C=C, **kw)
