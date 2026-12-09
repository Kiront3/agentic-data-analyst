"""Compilador de la capa semántica: QuerySpec -> SQL."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from analyst.models import Periodo, QuerySpec

ARCHIVO = Path(__file__).with_name("metrics.yaml")


class SpecInvalida(ValueError):
    pass


@dataclass(frozen=True)
class Metrica:
    nombre: str
    etiqueta: str
    base: str
    expr: str
    where: str
    aditiva: bool
    formato: str
    sinonimos: tuple[str, ...]


class CapaSemantica:
    def __init__(self, archivo: Path = ARCHIVO) -> None:
        crudo = yaml.safe_load(archivo.read_text(encoding="utf-8"))
        self.bases: dict[str, dict] = crudo["bases"]
        self.valores: dict[str, list[str]] = crudo["valores"]
        self.metricas: dict[str, Metrica] = {
            n: Metrica(
                n,
                m["etiqueta"],
                m["base"],
                m["expr"],
                m.get("where", ""),
                bool(m["aditiva"]),
                m["formato"],
                tuple(m.get("sinonimos", [])),
            )
            for n, m in crudo["metricas"].items()
        }

    def dimensiones_de(self, metrica: str) -> dict[str, str]:
        return self.bases[self.metricas[metrica].base]["dimensiones"]

    def catalogo(self) -> str:
        """Descripción compacta para el prompt del planificador."""
        lineas = ["MÉTRICAS:"]
        for m in self.metricas.values():
            dims = ", ".join(self.dimensiones_de(m.nombre))
            lineas.append(f"- {m.nombre}: {m.etiqueta}. Dimensiones: {dims}. Sinónimos: {', '.join(m.sinonimos)}")
        lineas.append("VALORES VÁLIDOS DE FILTRO:")
        lineas.extend(f"- {d}: {', '.join(v)}" for d, v in self.valores.items())
        return "\n".join(lineas)

    def validar(self, spec: QuerySpec) -> None:
        if spec.metrica not in self.metricas:
            raise SpecInvalida(f"Métrica desconocida: {spec.metrica}")
        dims = self.dimensiones_de(spec.metrica)
        for d in spec.dimensiones:
            if d not in dims:
                raise SpecInvalida(f"La métrica {spec.metrica} no se puede desglosar por {d}.")
        for d, v in spec.filtros.items():
            if d not in dims or d == "mes":
                raise SpecInvalida(f"La métrica {spec.metrica} no se puede filtrar por {d}.")
            if d in self.valores and v not in self.valores[d]:
                raise SpecInvalida(f"Valor desconocido para {d}: {v}")
            if not re.fullmatch(r"[\w .\-/áéíóúüñÁÉÍÓÚÜÑ]{1,60}", v):
                raise SpecInvalida(f"Valor de filtro no permitido para {d}.")
        if spec.limite is not None and not 1 <= spec.limite <= 500:
            raise SpecInvalida("El límite debe estar entre 1 y 500.")
        for p in (spec.periodo, spec.comparar_con):
            if p and p.fin < p.inicio:
                raise SpecInvalida("Periodo con fin anterior al inicio.")

    def _select(self, spec: QuerySpec, periodo: Periodo | None, alias: str = "valor") -> str:
        m = self.metricas[spec.metrica]
        base = self.bases[m.base]
        dims = base["dimensiones"]
        cols = [f"{dims[d]} AS {d}" for d in spec.dimensiones]
        cols.append(f"{m.expr} AS {alias}")
        donde = [m.where] if m.where else []
        if periodo:
            donde.append(f"{base['fecha']} BETWEEN DATE '{periodo.inicio}' AND DATE '{periodo.fin}'")
        for d, v in sorted(spec.filtros.items()):
            donde.append(f"{dims[d]} = '{v.replace(chr(39), chr(39) * 2)}'")
        sql = f"SELECT {', '.join(cols)} FROM {base['from']}"  # nosec B608 - expresiones del YAML propio y valores validados
        if donde:
            sql += " WHERE " + " AND ".join(donde)
        if spec.dimensiones:
            sql += " GROUP BY " + ", ".join(str(i + 1) for i in range(len(spec.dimensiones)))
        return sql

    def compilar(self, spec: QuerySpec) -> str:
        self.validar(spec)
        dims = spec.dimensiones
        if spec.comparar_con is None:
            sql = self._select(spec, spec.periodo)
            if dims:
                if spec.orden == "dimension" or "mes" in dims:
                    sql += " ORDER BY " + ", ".join(dims)
                else:
                    sql += f" ORDER BY valor {spec.orden.upper()} NULLS LAST, {', '.join(dims)}"
            if spec.limite:
                sql += f" LIMIT {spec.limite}"
            return sql

        actual = self._select(spec, spec.periodo, "valor")
        anterior = self._select(spec, spec.comparar_con, "valor_anterior")
        calculo = (
            "COALESCE(a.valor, 0) AS valor, COALESCE(b.valor_anterior, 0) AS valor_anterior, "
            "COALESCE(a.valor, 0) - COALESCE(b.valor_anterior, 0) AS cambio, "
            "CASE WHEN COALESCE(b.valor_anterior, 0) = 0 THEN NULL "
            "ELSE (COALESCE(a.valor, 0) - b.valor_anterior) / b.valor_anterior END AS cambio_pct"
        )
        if not dims:
            return f"WITH a AS ({actual}), b AS ({anterior}) SELECT {calculo} FROM a CROSS JOIN b"  # nosec B608
        union = ", ".join(f"COALESCE(a.{d}, b.{d}) AS {d}" for d in dims)
        cruce = " AND ".join(f"a.{d} = b.{d}" for d in dims)
        orden = "cambio ASC" if spec.orden == "asc" else "cambio DESC" if spec.orden == "desc" else ", ".join(dims)
        sql = (
            f"WITH a AS ({actual}), b AS ({anterior}) SELECT {union}, {calculo} "  # nosec B608
            f"FROM a FULL OUTER JOIN b ON {cruce} ORDER BY {orden}"
        )
        if spec.limite:
            sql += f" LIMIT {spec.limite}"
        return sql

    def total(self, spec: QuerySpec) -> QuerySpec:
        """La misma consulta sin desglose ni límite: sirve para conciliar."""
        return spec.model_copy(update={"dimensiones": [], "limite": None})


@lru_cache
def get_layer() -> CapaSemantica:
    return CapaSemantica()
