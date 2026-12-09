"""Contratos de datos que comparten los agentes."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field


class Periodo(BaseModel):
    inicio: date
    fin: date
    etiqueta: str = ""

    def dias(self) -> int:
        return (self.fin - self.inicio).days + 1


class QuerySpec(BaseModel):
    """Consulta expresada contra la capa semántica (no SQL libre)."""

    metrica: str
    dimensiones: list[str] = Field(default_factory=list)
    filtros: dict[str, str] = Field(default_factory=dict)
    periodo: Periodo | None = None
    comparar_con: Periodo | None = None
    orden: Literal["desc", "asc", "dimension"] = "desc"
    limite: int | None = None


class Paso(BaseModel):
    id: str
    proposito: str
    spec: QuerySpec | None = None
    consulta_libre: str | None = Field(
        default=None,
        description="Descripción en español de lo que hay que calcular, solo cuando la capa semántica "
        "no puede expresarlo. El agente de SQL escribe la consulta.",
    )


Intencion = Literal["valor", "desglose", "tendencia", "comparacion", "diagnostico", "preferencia", "fuera_de_alcance"]


class Plan(BaseModel):
    intencion: Intencion
    pasos: list[Paso] = Field(default_factory=list)
    razonamiento: str = ""
    preferencia: dict[str, str] | None = None


class ResultadoPaso(BaseModel):
    id: str
    proposito: str
    sql: str
    columnas: list[str]
    filas: list[list[Any]]
    ms: float
    intentos: int = 1
    error: str | None = None
    spec: QuerySpec | None = None


class Hallazgo(BaseModel):
    regla: str
    ok: bool
    detalle: str
    paso: str | None = None
    severidad: Literal["error", "aviso"] = "error"


class Narrativa(BaseModel):
    titulo: str
    resumen: str = Field(description="Respuesta directa en 2 a 4 frases, solo con cifras de los resultados.")
    hallazgos: list[str] = Field(default_factory=list)
    recomendaciones: list[str] = Field(default_factory=list)


class Driver(BaseModel):
    dimension: str
    miembro: str
    cambio: float
    cambio_pct: float | None
    contribucion: float  # fracción del cambio total que explica


class Respuesta(BaseModel):
    """Respuesta estructurada: lo que califican las evaluaciones."""

    tipo: Literal["escalar", "tabla", "comparacion", "diagnostico", "sin_datos", "preferencia", "error"]
    valor: float | None = None
    valor_anterior: float | None = None
    cambio_pct: float | None = None
    filas: list[dict[str, Any]] = Field(default_factory=list)
    drivers: list[Driver] = Field(default_factory=list)
    mensaje: str = ""
