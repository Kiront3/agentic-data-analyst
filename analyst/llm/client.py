"""Capa de modelos: enrutamiento por agente, costo, latencia y presupuesto.

Cada agente pide una salida estructurada (un modelo Pydantic). En modo
`anthropic` responde Claude; en modo `mock` responde la función determinista
que el propio agente entrega, de modo que el sistema completo corre y se
evalúa sin API keys. En ambos modos se contabilizan tokens, costo y latencia.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

import yaml
from pydantic import BaseModel

log = logging.getLogger("analyst.llm")
T = TypeVar("T", bound=BaseModel)
SALIDA_ESTIMADA_TOKENS = 600  # para proyectar el costo antes de llamar


class PresupuestoAgotado(RuntimeError):
    pass


class RespuestaRechazada(RuntimeError):
    """El modelo declinó la solicitud (stop_reason == 'refusal')."""


@dataclass(frozen=True)
class Asignacion:
    modelo: str
    esfuerzo: str
    max_tokens: int


class Enrutador:
    def __init__(self, archivo: Path, perfil: str = "") -> None:
        cfg = yaml.safe_load(Path(archivo).read_text(encoding="utf-8"))
        self.precios: dict[str, tuple[float, float]] = {m: (p[0], p[1]) for m, p in cfg["precios"].items()}
        self.degradacion: dict[str, str] = cfg.get("degradacion", {})
        self.presupuesto: float = float(cfg["presupuesto_usd_por_pregunta"])
        self.slo_ms: dict[str, float] = cfg.get("slo_latencia_ms", {})
        self.perfil = perfil or cfg["perfil_por_defecto"]
        if self.perfil not in cfg["perfiles"]:
            raise ValueError(f"Perfil desconocido: {self.perfil}. Opciones: {', '.join(cfg['perfiles'])}")
        self.perfiles = list(cfg["perfiles"])
        self._agentes = {
            a: Asignacion(v["modelo"], v["esfuerzo"], int(v["max_tokens"]))
            for a, v in cfg["perfiles"][self.perfil].items()
        }
        for a in self._agentes.values():
            if a.modelo not in self.precios:
                raise ValueError(f"Falta el precio de {a.modelo} en {archivo}")

    def asignacion(self, agente: str) -> Asignacion:
        return self._agentes[agente]

    def costo(self, modelo: str, entrada: int, salida: int) -> float:
        p_in, p_out = self.precios[modelo]
        return (entrada * p_in + salida * p_out) / 1_000_000


@dataclass
class Llamada:
    agente: str
    modelo: str
    tokens_entrada: int
    tokens_salida: int
    costo_usd: float
    latencia_ms: float
    degradado_desde: str | None = None
    excede_slo: bool = False


@dataclass
class Contador:
    """Uso acumulado de una pregunta."""

    presupuesto_usd: float
    llamadas: list[Llamada] = field(default_factory=list)
    eventos: list[str] = field(default_factory=list)

    @property
    def costo_usd(self) -> float:
        return sum(c.costo_usd for c in self.llamadas)

    @property
    def latencia_llm_ms(self) -> float:
        return sum(c.latencia_ms for c in self.llamadas)

    def resumen(self) -> dict[str, Any]:
        por_agente: dict[str, dict[str, Any]] = {}
        for c in self.llamadas:
            a = por_agente.setdefault(
                c.agente,
                {
                    "modelo": c.modelo,
                    "llamadas": 0,
                    "tokens_entrada": 0,
                    "tokens_salida": 0,
                    "costo_usd": 0.0,
                    "latencia_ms": 0.0,
                },
            )
            a["modelo"] = c.modelo
            a["llamadas"] += 1
            a["tokens_entrada"] += c.tokens_entrada
            a["tokens_salida"] += c.tokens_salida
            a["costo_usd"] = round(a["costo_usd"] + c.costo_usd, 6)
            a["latencia_ms"] = round(a["latencia_ms"] + c.latencia_ms, 1)
        return {
            "costo_usd": round(self.costo_usd, 6),
            "presupuesto_usd": self.presupuesto_usd,
            "llamadas": len(self.llamadas),
            "latencia_llm_ms": round(self.latencia_llm_ms, 1),
            "por_agente": por_agente,
            "eventos": self.eventos,
        }


def estimar_tokens(texto: str) -> int:
    return max(1, len(texto) // 4)


class Proveedor:
    """Interfaz mínima de un proveedor de modelos."""

    def generar(
        self, asignacion: Asignacion, sistema: str, prompt: str, esquema: type[T], mock: Callable[[], T]
    ) -> tuple[T, int, int]:
        raise NotImplementedError


class ProveedorMock(Proveedor):
    def generar(self, asignacion, sistema, prompt, esquema, mock):  # noqa: ANN001, ANN201
        salida = mock()
        return salida, estimar_tokens(sistema + prompt), estimar_tokens(salida.model_dump_json())


class ProveedorAnthropic(Proveedor):
    def __init__(self) -> None:
        import anthropic

        self._anthropic = anthropic
        self._cliente = anthropic.Anthropic()  # credenciales del entorno

    def generar(self, asignacion, sistema, prompt, esquema, mock):  # noqa: ANN001, ANN201
        # El sistema se marca como cacheable: catálogo y reglas se repiten en cada pregunta.
        r = self._cliente.messages.parse(
            model=asignacion.modelo,
            max_tokens=asignacion.max_tokens,
            system=[{"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": asignacion.esfuerzo},
            output_format=esquema,
        )
        if r.stop_reason == "refusal":
            raise RespuestaRechazada(f"{asignacion.modelo} declinó la solicitud.")
        if r.parsed_output is None:
            raise RuntimeError(f"Salida no estructurada de {asignacion.modelo} (stop_reason={r.stop_reason}).")
        u = r.usage
        entrada = u.input_tokens + (u.cache_creation_input_tokens or 0) + (u.cache_read_input_tokens or 0)
        return r.parsed_output, entrada, u.output_tokens


class LLM:
    def __init__(self, enrutador: Enrutador, proveedor: Proveedor) -> None:
        self.enrutador = enrutador
        self.proveedor = proveedor

    def _elegir(self, agente: str, contador: Contador, tokens_entrada: int) -> tuple[Asignacion, str | None]:
        """Devuelve el modelo que cabe en el presupuesto, degradando si hace falta."""
        asignacion = self.enrutador.asignacion(agente)
        original = asignacion.modelo
        modelo: str | None = original
        while modelo:
            proyectado = self.enrutador.costo(modelo, tokens_entrada, SALIDA_ESTIMADA_TOKENS)
            if contador.costo_usd + proyectado <= contador.presupuesto_usd:
                if modelo != original:
                    contador.eventos.append(f"{agente}: presupuesto justo, se usó {modelo} en lugar de {original}")
                    return Asignacion(modelo, asignacion.esfuerzo, asignacion.max_tokens), original
                return asignacion, None
            modelo = self.enrutador.degradacion.get(modelo)
        raise PresupuestoAgotado(
            f"El presupuesto de {contador.presupuesto_usd:.4f} USD no alcanza para llamar a {agente} "
            f"(gastado {contador.costo_usd:.4f} USD)."
        )

    def estructurado(
        self, agente: str, sistema: str, prompt: str, esquema: type[T], mock: Callable[[], T], contador: Contador
    ) -> T:
        """Llama al modelo del agente. Si no hay presupuesto o el proveedor falla, responde el respaldo
        determinista del agente (`mock`) y el motivo queda en los eventos de la pregunta."""
        try:
            asignacion, degradado = self._elegir(agente, contador, estimar_tokens(sistema + prompt))
        except PresupuestoAgotado as e:
            contador.eventos.append(f"{agente}: {e} Se usó el respaldo determinista.")
            return mock()
        inicio = time.perf_counter()
        try:
            salida, t_in, t_out = self.proveedor.generar(asignacion, sistema, prompt, esquema, mock)
        except Exception as e:  # noqa: BLE001 - cualquier fallo del proveedor degrada, no tumba la pregunta
            if isinstance(self.proveedor, ProveedorMock):
                raise
            log.warning("llm agente=%s fallo=%s", agente, e)
            contador.eventos.append(f"{agente}: fallo del modelo ({type(e).__name__}); respaldo determinista")
            return mock()
        ms = (time.perf_counter() - inicio) * 1000
        slo = self.enrutador.slo_ms.get(agente)
        excede = bool(slo and ms > slo)
        if excede:
            contador.eventos.append(f"{agente}: {ms:.0f} ms supera el objetivo de {slo:.0f} ms")
        contador.llamadas.append(
            Llamada(
                agente,
                asignacion.modelo,
                t_in,
                t_out,
                self.enrutador.costo(asignacion.modelo, t_in, t_out),
                ms,
                degradado,
                excede,
            )
        )
        log.info("llm agente=%s modelo=%s in=%d out=%d ms=%.0f", agente, asignacion.modelo, t_in, t_out, ms)
        return salida


def crear_llm(modo: str, archivo_modelos: Path, perfil: str = "") -> LLM:
    proveedor: Proveedor = ProveedorAnthropic() if modo == "anthropic" else ProveedorMock()
    return LLM(Enrutador(archivo_modelos, perfil), proveedor)
