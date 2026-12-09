"""Utilidades de texto en español y un BM25 pequeño sin dependencias."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

STOPWORDS = set(
    [
        "a",
        "al",
        "algo",
        "como",
        "con",
        "cual",
        "cuales",
        "cuando",
        "de",
        "del",
        "el",
        "ella",
        "en",
        "entre",
        "era",
        "es",
        "esa",
        "ese",
        "eso",
        "esta",
        "este",
        "fue",
        "ha",
        "hay",
        "la",
        "las",
        "le",
        "lo",
        "los",
        "me",
        "mi",
        "muy",
        "no",
        "nos",
        "o",
        "para",
        "pero",
        "por",
        "que",
        "se",
        "sin",
        "su",
        "sus",
        "un",
        "una",
        "uno",
        "y",
        "ya",
        "cuanto",
        "cuanta",
        "cuantos",
        "cuantas",
        "fueron",
        "hubo",
        "son",
        "the",
        "of",
    ]
)


def normalizar(texto: str) -> str:
    sin = unicodedata.normalize("NFKD", texto.lower())
    sin = "".join(c for c in sin if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", sin).strip()


def tokens(texto: str) -> list[str]:
    crudos = re.findall(r"[a-z0-9_]+", normalizar(texto))
    salida = []
    for t in crudos:
        if t in STOPWORDS or len(t) < 2:
            continue
        # plural -> singular aproximado: "regiones" y "región" deben coincidir
        if len(t) > 4 and t.endswith("es"):
            t = t[:-2]
        elif len(t) > 3 and t.endswith("s"):
            t = t[:-1]
        salida.append(t)
    return salida


class BM25:
    def __init__(self, documentos: list[str], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.docs = [tokens(d) for d in documentos]
        self.largos = [len(d) for d in self.docs]
        self.promedio = (sum(self.largos) / len(self.docs)) if self.docs else 0.0
        self.frecuencias = [Counter(d) for d in self.docs]
        df: Counter[str] = Counter()
        for d in self.docs:
            df.update(set(d))
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def puntuar(self, consulta: str) -> list[float]:
        q = tokens(consulta)
        puntajes = []
        for tf, largo in zip(self.frecuencias, self.largos, strict=True):
            s = 0.0
            for t in q:
                if t not in tf:
                    continue
                f = tf[t]
                s += (
                    self.idf[t]
                    * f
                    * (self.k1 + 1)
                    / (f + self.k1 * (1 - self.b + self.b * largo / (self.promedio or 1)))
                )
            puntajes.append(s)
        return puntajes

    def top(self, consulta: str, k: int = 3, minimo: float = 0.1) -> list[tuple[int, float]]:
        orden = sorted(enumerate(self.puntuar(consulta)), key=lambda x: -x[1])
        return [(i, s) for i, s in orden[:k] if s >= minimo]
