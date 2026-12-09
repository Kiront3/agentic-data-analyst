"""Formato de cifras para el informe."""

from __future__ import annotations

from datetime import date
from typing import Any


def moneda(v: float, unidades: str | None = None) -> str:
    signo = "-" if v < 0 else ""
    a = abs(v)
    if unidades == "miles":
        return f"{signo}${a / 1e3:,.1f} mil"
    if unidades == "millones" or a >= 1e6:
        return f"{signo}${a / 1e6:,.2f} millones"
    if a >= 1e4:
        return f"{signo}${a / 1e3:,.1f} mil"
    return f"{signo}${a:,.2f}"


def valor(v: Any, formato: str, unidades: str | None = None) -> str:
    if v is None:
        return "s/d"
    if formato == "moneda":
        return moneda(float(v), unidades)
    if formato == "porcentaje":
        return f"{float(v) * 100:.1f} %"
    return f"{float(v):,.0f}"


def pct(v: float | None) -> str:
    return "s/d" if v is None else f"{v * 100:+.1f} %"


def celda(v: Any, columna: str, formato: str, unidades: str | None = None) -> str:
    if v is None:
        return "s/d"
    if columna == "cambio_pct":
        return pct(float(v))
    if columna in ("valor", "valor_anterior", "cambio"):
        return valor(v, formato, unidades)
    if isinstance(v, date):
        return v.strftime("%Y-%m") if columna == "mes" else v.isoformat()
    return str(v)
