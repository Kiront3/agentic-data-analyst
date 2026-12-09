"""Gráficas del informe (matplotlib, sin pantalla).

Una sola forma por tipo de resultado: línea para tendencias, barras
horizontales ordenadas para desgloses y barras de cambio con color por signo
para comparaciones. Un solo eje, rejilla tenue y etiquetas directas.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from analyst.models import ResultadoPaso  # noqa: E402

AZUL, NARANJA = "#257de0", "#f47230"
TINTA, TINTA_2, REJILLA, EJE = "#191919", "#666666", "#e7e7e7", "#c2c2c2"


def _corto(v: float, formato: str) -> str:
    a = abs(v)
    if formato == "porcentaje":
        return f"{v * 100:.1f} %"
    pre = "$" if formato == "moneda" else ""
    signo = "-" if v < 0 else ""
    if a >= 1e6:
        return f"{signo}{pre}{a / 1e6:.1f} M"
    if a >= 1e4:
        return f"{signo}{pre}{a / 1e3:.0f} k"
    return f"{signo}{pre}{a:,.0f}"


def _base(ax: plt.Axes, titulo: str) -> None:
    ax.set_title(titulo, loc="left", fontsize=11, color=TINTA, pad=10, fontweight="bold")
    for lado in ("top", "right", "left"):
        ax.spines[lado].set_visible(False)
    ax.spines["bottom"].set_color(EJE)
    ax.tick_params(colors=TINTA_2, labelsize=9, length=0)


def _etiqueta(r: ResultadoPaso, fila: list) -> str:
    dims = r.spec.dimensiones if r.spec else r.columnas[:1]
    partes = []
    for d in dims:
        v = fila[r.columnas.index(d)]
        partes.append(v.strftime("%Y-%m") if isinstance(v, date) else str(v))
    return " / ".join(partes)


def _barras(ax: plt.Axes, etiquetas: list[str], valores: list[float], formato: str, por_signo: bool) -> None:
    orden = list(range(len(valores)))[::-1]
    y = [etiquetas[i] for i in orden]
    x = [valores[i] for i in orden]
    colores = [(NARANJA if v < 0 else AZUL) for v in x] if por_signo else AZUL
    ax.barh(y, x, color=colores, height=0.55)
    ax.axvline(0, color=EJE, linewidth=1)
    ax.xaxis.set_visible(False)
    ax.spines["bottom"].set_visible(False)
    tope = max((abs(v) for v in x), default=1) or 1
    for yi, v in zip(y, x, strict=True):
        ax.text(
            v + (tope * 0.02 if v >= 0 else -tope * 0.02),
            yi,
            _corto(v, formato),
            va="center",
            ha="left" if v >= 0 else "right",
            fontsize=9,
            color=TINTA,
        )
    ax.set_xlim(min(0, min(x, default=0)) - tope * 0.22, max(0, max(x, default=0)) + tope * 0.22)


def graficar(r: ResultadoPaso, formato: str, destino: Path) -> Path | None:
    """Dibuja el resultado de un paso. Devuelve None si una gráfica no aporta (una sola cifra)."""
    if r.error or not r.spec or not r.spec.dimensiones or len(r.filas) < 2:
        return None
    filas = [f for f in r.filas if f[r.columnas.index("valor")] is not None]
    etiquetas = [_etiqueta(r, f) for f in filas]
    comparacion = "cambio" in r.columnas
    fig, ax = plt.subplots(figsize=(7.2, max(2.4, 0.42 * len(filas) + 1.2)), dpi=150)
    if "mes" in r.spec.dimensiones and not comparacion:
        valores = [float(f[r.columnas.index("valor")]) for f in filas]
        fig.set_size_inches(7.2, 3.2)
        ax.plot(etiquetas, valores, color=AZUL, linewidth=2, marker="o", markersize=5)
        ax.grid(axis="y", color=REJILLA, linewidth=0.8)
        ax.set_axisbelow(True)
        ax.yaxis.set_major_formatter(lambda v, _: _corto(v, formato))
        ax.set_ylim(bottom=0)
        ax.tick_params(axis="x", rotation=45 if len(etiquetas) > 8 else 0)
        i_max, i_min = valores.index(max(valores)), valores.index(min(valores))
        for i in {i_max, i_min, len(valores) - 1}:  # etiquetas selectivas, no en cada punto
            ax.annotate(
                _corto(valores[i], formato),
                (etiquetas[i], valores[i]),
                textcoords="offset points",
                xytext=(0, 8),
                ha="center",
                fontsize=9,
                color=TINTA,
            )
        _base(ax, r.proposito)
    elif comparacion:
        valores = [float(f[r.columnas.index("cambio")] or 0) for f in filas]
        _barras(ax, etiquetas, valores, formato, por_signo=True)
        _base(ax, f"Cambio: {r.proposito}")
    else:
        valores = [float(f[r.columnas.index("valor")]) for f in filas]
        _barras(ax, etiquetas, valores, formato, por_signo=False)
        _base(ax, r.proposito)
    fig.tight_layout()
    destino.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destino, facecolor="white")
    plt.close(fig)
    return destino
