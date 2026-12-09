"""RAG sobre la documentación de los datos (diccionario, métricas, reglas de negocio).

Parte cada Markdown por encabezado y recupera con BM25. Para un corpus de
documentación de datos (decenas de páginas, vocabulario exacto de columnas y
métricas) la búsqueda léxica acierta más que los embeddings y no cuesta nada.
`Retriever` es la interfaz a sustituir si el corpus crece.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from analyst.text import BM25


@dataclass(frozen=True)
class Fragmento:
    fuente: str
    seccion: str
    texto: str

    @property
    def cita(self) -> str:
        return f"{self.fuente} › {self.seccion}"


def partir(md: str, fuente: str) -> list[Fragmento]:
    fragmentos, titulo, buffer = [], "Introducción", []

    def cerrar() -> None:
        cuerpo = "\n".join(buffer).strip()
        if cuerpo:
            fragmentos.append(Fragmento(fuente, titulo, cuerpo))

    for linea in md.splitlines():
        m = re.match(r"^#{1,3}\s+(.*)", linea)
        if m:
            cerrar()
            titulo, buffer = m.group(1).strip(), []
        else:
            buffer.append(linea)
    cerrar()
    return fragmentos


class Retriever:
    def __init__(self, docs_dir: Path) -> None:
        self.fragmentos: list[Fragmento] = []
        for archivo in sorted(Path(docs_dir).glob("*.md")):
            self.fragmentos.extend(partir(archivo.read_text(encoding="utf-8"), archivo.name))
        self._indice = BM25([f"{f.seccion}\n{f.texto}" for f in self.fragmentos])

    def buscar(self, consulta: str, k: int = 4) -> list[Fragmento]:
        return [self.fragmentos[i] for i, _ in self._indice.top(consulta, k)]
