"""Memoria a largo plazo del analista, por usuario, en SQLite.

Guarda dos tipos de recuerdo:

- `preferencia`: lo que el usuario pidió recordar ("cuando diga ventas me
  refiero a margen bruto", "muéstrame los montos en miles").
- `episodio`: preguntas ya respondidas y validadas, con su plan. Sirven de
  ejemplo para el planificador y, si la pregunta se repite, evitan volver a
  llamar al modelo (ahorro de costo y latencia).
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from analyst.text import BM25, normalizar

ESQUEMA = """
CREATE TABLE IF NOT EXISTS recuerdos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('preferencia', 'episodio')),
    clave TEXT NOT NULL,
    texto TEXT NOT NULL,
    datos TEXT NOT NULL,
    creado REAL NOT NULL,
    usos INTEGER NOT NULL DEFAULT 0,
    UNIQUE (usuario, tipo, clave)
);
"""
MAX_EPISODIOS_POR_USUARIO = 500


@dataclass
class Recuerdo:
    id: int
    tipo: str
    clave: str
    texto: str
    datos: dict[str, Any]
    usos: int


class Memoria:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(self.path, check_same_thread=False)
        self._lock = threading.RLock()  # la API atiende en varios hilos sobre una sola conexión
        self._con.execute(ESQUEMA)
        self._con.commit()

    def _filas(self, usuario: str, tipo: str) -> list[Recuerdo]:
        with self._lock:
            cur = self._con.execute(
                "SELECT id, tipo, clave, texto, datos, usos FROM recuerdos "
                "WHERE usuario = ? AND tipo = ? ORDER BY creado",
                (usuario, tipo),
            )
            return [Recuerdo(i, t, c, x, json.loads(d), u) for i, t, c, x, d, u in cur.fetchall()]

    def _guardar(self, usuario: str, tipo: str, clave: str, texto: str, datos: dict[str, Any]) -> None:
        with self._lock:
            self._con.execute(
                "INSERT INTO recuerdos (usuario, tipo, clave, texto, datos, creado) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (usuario, tipo, clave) DO UPDATE SET texto = excluded.texto, "
                "datos = excluded.datos, creado = excluded.creado",
                (usuario, tipo, clave, texto, json.dumps(datos, default=str, ensure_ascii=False), time.time()),
            )
            self._con.commit()

    # --- preferencias -------------------------------------------------------
    def guardar_preferencia(self, usuario: str, pref: dict[str, str], texto: str) -> None:
        clave = f"{pref.get('tipo', 'nota')}:{pref.get('termino', '')}"
        self._guardar(usuario, "preferencia", clave, texto, pref)

    def preferencias(self, usuario: str) -> list[Recuerdo]:
        return self._filas(usuario, "preferencia")

    # --- episodios ----------------------------------------------------------
    def guardar_episodio(self, usuario: str, pregunta: str, plan: dict[str, Any], firma: str) -> None:
        with self._lock:
            self._guardar(usuario, "episodio", normalizar(pregunta), pregunta, {"plan": plan, "firma": firma})
            self._con.execute(
                "DELETE FROM recuerdos WHERE usuario = ? AND tipo = 'episodio' AND id NOT IN ("
                "SELECT id FROM recuerdos WHERE usuario = ? AND tipo = 'episodio' ORDER BY creado DESC LIMIT ?)",
                (usuario, usuario, MAX_EPISODIOS_POR_USUARIO),
            )
            self._con.commit()

    def episodio_exacto(self, usuario: str, pregunta: str, firma: str) -> Recuerdo | None:
        """Misma pregunta y mismas preferencias vigentes: se puede reutilizar el plan."""
        with self._lock:
            cur = self._con.execute(
                "SELECT id, tipo, clave, texto, datos, usos FROM recuerdos "
                "WHERE usuario = ? AND tipo = 'episodio' AND clave = ?",
                (usuario, normalizar(pregunta)),
            )
            fila = cur.fetchone()
            if not fila:
                return None
            r = Recuerdo(fila[0], fila[1], fila[2], fila[3], json.loads(fila[4]), fila[5])
            if r.datos.get("firma") != firma:
                return None
            self._con.execute("UPDATE recuerdos SET usos = usos + 1 WHERE id = ?", (r.id,))
            self._con.commit()
            return r

    def episodios_similares(self, usuario: str, pregunta: str, k: int = 3) -> list[Recuerdo]:
        episodios = self._filas(usuario, "episodio")
        if not episodios:
            return []
        indice = BM25([e.texto for e in episodios])
        return [episodios[i] for i, _ in indice.top(pregunta, k, minimo=1.0)]

    def olvidar(self, usuario: str) -> int:
        with self._lock:
            cur = self._con.execute("DELETE FROM recuerdos WHERE usuario = ?", (usuario,))
            self._con.commit()
            return cur.rowcount

    def close(self) -> None:
        self._con.close()
