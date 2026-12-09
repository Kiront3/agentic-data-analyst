"""Ejecutor de SQL de solo lectura con guardas.

Ninguna consulta escrita por un modelo llega al warehouse sin pasar por
`check_sql`: una sola sentencia SELECT, solo tablas permitidas, sin columnas
de datos personales, sin funciones que lean archivos o la red, y con LIMIT.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import sqlglot
from sqlglot import exp

TABLAS_PERMITIDAS = {"clientes", "productos", "pedidos", "pedido_lineas", "gasto_marketing", "quiebres_stock"}
COLUMNAS_PII = {"nombre": {"clientes"}, "email": {"clientes"}}
FUNCIONES_PROHIBIDAS_PREFIJOS = (
    "read_",
    "glob",
    "parquet_",
    "sniff_",
    "duckdb_",
    "pragma_",
    "getenv",
    "current_setting",
    "http_",
    "query",
    "sqlite_",
    "postgres_",
    "iceberg_",
    "delta_",
    "shell",
    "system",
)
NODOS_PROHIBIDOS = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.Command,
    exp.Copy,
    exp.Attach,
    exp.Detach,
    exp.Pragma,
    exp.Set,
    exp.Use,
    exp.Merge,
    exp.TruncateTable,
    exp.Into,
)


class SQLRechazado(ValueError):
    """La consulta viola una regla de seguridad."""


class SQLError(RuntimeError):
    """La consulta es válida pero falló al ejecutarse."""


@dataclass
class Resultado:
    sql: str
    columnas: list[str]
    filas: list[list[Any]]
    ms: float
    truncado: bool = False
    registros: list[dict[str, Any]] = field(init=False)

    def __post_init__(self) -> None:
        self.registros = [dict(zip(self.columnas, f, strict=True)) for f in self.filas]


def check_sql(sql: str, max_rows: int = 500) -> str:
    """Valida la consulta y devuelve la versión segura (con LIMIT)."""
    try:
        sentencias = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except sqlglot.errors.SqlglotError as e:
        raise SQLRechazado(f"SQL inválido: {e}") from e
    if len(sentencias) != 1:
        raise SQLRechazado("Solo se permite una sentencia.")
    arbol = sentencias[0]
    if not isinstance(arbol, exp.Select | exp.SetOperation):
        raise SQLRechazado("Solo se permiten consultas SELECT.")
    for nodo in arbol.walk():
        if isinstance(nodo, NODOS_PROHIBIDOS):
            raise SQLRechazado(f"Operación no permitida: {type(nodo).__name__}.")

    ctes = {c.alias_or_name.lower() for c in arbol.find_all(exp.CTE)}
    tablas_reales: set[str] = set()
    for tabla in arbol.find_all(exp.Table):
        nombre = tabla.name.lower()
        if not nombre:  # función de tabla, p. ej. read_csv('...')
            raise SQLRechazado("No se permiten funciones de tabla.")
        if tabla.db or tabla.catalog:
            raise SQLRechazado("No se permiten esquemas ni catálogos externos.")
        if nombre in ctes:
            continue
        if nombre not in TABLAS_PERMITIDAS:
            raise SQLRechazado(f"Tabla no permitida: {nombre}.")
        tablas_reales.add(nombre)

    for fn in arbol.find_all(exp.Func):
        nombre = (fn.name if isinstance(fn, exp.Anonymous) else fn.sql_name()).lower()
        if nombre.startswith(FUNCIONES_PROHIBIDAS_PREFIJOS):
            raise SQLRechazado(f"Función no permitida: {nombre}.")

    if any(True for _ in arbol.find_all(exp.Star)) and tablas_reales & {"clientes"}:
        # COUNT(*) es inofensivo; SELECT * sobre clientes expondría nombre y email
        for star in arbol.find_all(exp.Star):
            if not isinstance(star.parent, exp.Count):
                raise SQLRechazado("SELECT * no está permitido sobre la tabla clientes (datos personales).")
    alias_a_tabla = {t.alias_or_name.lower(): t.name.lower() for t in arbol.find_all(exp.Table)}
    for col in arbol.find_all(exp.Column):
        tablas_pii = COLUMNAS_PII.get(col.name.lower())
        if not tablas_pii:
            continue
        origen = alias_a_tabla.get(col.table.lower()) if col.table else None
        # con calificador se sabe de qué tabla viene; sin él, se rechaza si hay una tabla sensible
        if (origen in tablas_pii) or (origen is None and tablas_pii & tablas_reales):
            raise SQLRechazado(f"Columna con datos personales no permitida: {col.name}.")

    limite = arbol.args.get("limit")
    actual = None
    if limite is not None:
        try:
            actual = int(limite.expression.this)
        except (AttributeError, TypeError, ValueError):
            actual = None
    if actual is None or actual > max_rows:
        arbol = arbol.limit(max_rows)
    return arbol.sql(dialect="duckdb")


def conectar(path: Path | str) -> duckdb.DuckDBPyConnection:
    """Conexión de solo lectura, sin acceso a archivos ni red y con la configuración bloqueada.

    DuckDB comparte una instancia por archivo dentro del proceso, así que todas las conexiones
    al warehouse deben abrirse con esta misma configuración.
    """
    return duckdb.connect(
        str(path), read_only=True, config={"enable_external_access": False, "lock_configuration": True}
    )


class Warehouse:
    def __init__(self, path: Path, max_rows: int = 500, timeout_s: float = 10.0) -> None:
        if not Path(path).exists():
            raise FileNotFoundError(f"No existe el warehouse en {path}. Ejecuta `analyst seed`.")
        self.path = Path(path)
        self.max_rows = max_rows
        self.timeout_s = timeout_s

    def _connect(self) -> duckdb.DuckDBPyConnection:
        return conectar(self.path)

    def run(self, sql: str) -> Resultado:
        seguro = check_sql(sql, self.max_rows)
        con = self._connect()
        timer = threading.Timer(self.timeout_s, con.interrupt)
        inicio = time.perf_counter()
        try:
            timer.start()
            cur = con.execute(seguro)
            columnas = [d[0] for d in cur.description]
            filas = [list(f) for f in cur.fetchmany(self.max_rows + 1)]
        except duckdb.InterruptException as e:
            raise SQLError(f"La consulta superó el límite de {self.timeout_s:.0f} s.") from e
        except duckdb.Error as e:
            raise SQLError(str(e)) from e
        finally:
            timer.cancel()
            con.close()
        truncado = len(filas) >= self.max_rows
        return Resultado(seguro, columnas, filas[: self.max_rows], (time.perf_counter() - inicio) * 1000, truncado)

    def trusted_scalar(self, sql: str) -> Any:
        """Consulta interna escrita por nosotros (no por un modelo)."""
        con = self._connect()
        try:
            fila = con.execute(sql).fetchone()
            return fila[0] if fila else None
        finally:
            con.close()

    def schema_text(self) -> str:
        con = self._connect()
        try:
            filas = con.execute(
                "SELECT table_name, column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'main' ORDER BY table_name, ordinal_position"
            ).fetchall()
        finally:
            con.close()
        tablas: dict[str, list[str]] = {}
        for t, c, tipo in filas:
            if t in COLUMNAS_PII.get(c, set()):
                continue
            tablas.setdefault(t, []).append(f"{c} {tipo}")
        return "\n".join(f"{t}({', '.join(cols)})" for t, cols in tablas.items())

    def rango_fechas(self) -> tuple[Any, Any]:
        con = self._connect()
        try:
            return con.execute("SELECT MIN(fecha), MAX(fecha) FROM pedidos").fetchone()
        finally:
            con.close()
