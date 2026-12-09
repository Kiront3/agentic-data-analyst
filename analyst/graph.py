"""Orquestación con LangGraph.

recordar -> planificar -> consultar -> validar -> informar -> memorizar
                ^                         |
                +------ replanear --------+   (solo si el validador rechaza el plan)
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from datetime import date
from pathlib import Path
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from analyst.agents import planner, reporter, sql_agent, validator
from analyst.config import Settings, get_settings
from analyst.llm.client import LLM, Contador, crear_llm
from analyst.memory.store import Memoria, Recuerdo
from analyst.models import Hallazgo, Narrativa, Plan, Respuesta, ResultadoPaso
from analyst.rag.retriever import Fragmento, Retriever
from analyst.semantic.layer import CapaSemantica, get_layer
from analyst.warehouse.db import Warehouse

MAX_PLANES = 2
MAX_PREGUNTA = 2000


class Estado(TypedDict, total=False):
    id: str
    pregunta: str
    usuario: str
    contador: Contador
    fragmentos: list[Fragmento]
    preferencias: list[Recuerdo]
    episodios: list[Recuerdo]
    firma: str
    plan: Plan
    desde_memoria: bool
    planes: int
    retro: str
    resultados: list[ResultadoPaso]
    hallazgos: list[Hallazgo]
    salida: dict[str, Any]


class Resultado(BaseModel):
    id: str
    pregunta: str
    respuesta: Respuesta
    narrativa: Narrativa
    informe_md: str
    rutas: dict[str, str]
    graficas: list[str]
    plan: Plan
    pasos: list[ResultadoPaso]
    hallazgos: list[Hallazgo]
    fuentes: list[str]
    uso: dict[str, Any]
    desde_memoria: bool
    latencia_ms: float


class Analista:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        llm: LLM | None = None,
        memoria: Memoria | None = None,
        guardar_informes: bool = True,
    ) -> None:
        self.settings = settings or get_settings()
        s = self.settings
        self.wh = Warehouse(s.warehouse_path, s.sql_max_rows, s.sql_timeout_s)
        self.capa: CapaSemantica = get_layer()
        self.retriever = Retriever(s.docs_dir)
        self.memoria = memoria or Memoria(s.memory_path)
        self.llm = llm or crear_llm(s.llm_mode, s.models_file, s.profile)
        self.guardar_informes = guardar_informes
        self.hoy: date = self.wh.rango_fechas()[1]
        self.grafo = self._construir()

    # --- nodos ---------------------------------------------------------------
    def _recordar(self, e: Estado) -> Estado:
        prefs = self.memoria.preferencias(e["usuario"])
        firma = hashlib.sha256(
            json.dumps([sorted(p.datos.items()) for p in prefs] + [str(self.hoy)], ensure_ascii=False).encode()
        ).hexdigest()[:16]
        return {
            "preferencias": prefs,
            "firma": firma,
            "episodios": self.memoria.episodios_similares(e["usuario"], e["pregunta"]),
            "fragmentos": self.retriever.buscar(e["pregunta"]),
        }

    def _planificar(self, e: Estado) -> Estado:
        planes = e.get("planes", 0)
        if planes == 0:
            previo = self.memoria.episodio_exacto(e["usuario"], e["pregunta"], e["firma"])
            if previo:
                e["contador"].eventos.append("planificador: plan reutilizado de la memoria (sin llamada al modelo)")
                return {"plan": Plan.model_validate(previo.datos["plan"]), "desde_memoria": True, "planes": 1}
        pregunta = e["pregunta"]
        if e.get("retro"):
            pregunta += f"\n\n[El validador rechazó el plan anterior: {e['retro']}]"
        plan = planner.planear(
            pregunta,
            llm=self.llm,
            contador=e["contador"],
            capa=self.capa,
            hoy=self.hoy,
            fragmentos=e["fragmentos"],
            preferencias=e["preferencias"],
            episodios=e["episodios"],
        )
        return {"plan": plan, "desde_memoria": False, "planes": planes + 1}

    def _consultar(self, e: Estado) -> Estado:
        return {
            "resultados": sql_agent.ejecutar_plan(
                e["plan"],
                wh=self.wh,
                capa=self.capa,
                llm=self.llm,
                contador=e["contador"],
                fragmentos=e["fragmentos"],
                max_reintentos=self.settings.sql_max_retries,
            )
        }

    def _validar(self, e: Estado) -> Estado:
        hallazgos = validator.validar(
            e["pregunta"], e["plan"], e["resultados"], wh=self.wh, capa=self.capa, llm=self.llm, contador=e["contador"]
        )
        rechazo = next((h for h in hallazgos if not h.ok and h.regla in ("pertinencia", "ejecucion")), None)
        return {"hallazgos": hallazgos, "retro": rechazo.detalle if rechazo else ""}

    def _preferencia(self, e: Estado) -> Estado:
        pref = e["plan"].preferencia or {}
        self.memoria.guardar_preferencia(e["usuario"], pref, e["pregunta"])
        if pref.get("tipo") == "alias_metrica":
            mensaje = (
                f"Entendido. Cuando digas «{pref['termino']}» usaré "
                f"{self.capa.metricas[pref['valor']].etiqueta.lower()}."
            )
        elif pref.get("tipo") == "unidades":
            mensaje = f"Entendido. Mostraré los montos en {pref['valor']}."
        else:
            mensaje = "Entendido. Lo tendré en cuenta en las próximas preguntas."
        return {
            "resultados": [],
            "hallazgos": [],
            "salida": {
                "respuesta": Respuesta(tipo="preferencia", mensaje=mensaje),
                "narrativa": Narrativa(titulo="Preferencia guardada", resumen=mensaje),
                "informe_md": mensaje,
                "graficas": [],
                "rutas": {},
            },
        }

    def _informar(self, e: Estado) -> Estado:
        unidades = next((p.datos["valor"] for p in e["preferencias"] if p.datos.get("tipo") == "unidades"), None)
        destino = self.settings.reports_dir / e["id"] if self.guardar_informes else None
        return {
            "salida": reporter.informar(
                e["pregunta"],
                e["plan"],
                e.get("resultados", []),
                e.get("hallazgos", []),
                capa=self.capa,
                llm=self.llm,
                contador=e["contador"],
                fragmentos=e["fragmentos"],
                unidades=unidades,
                destino=Path(destino) if destino else None,
            )
        }

    def _memorizar(self, e: Estado) -> Estado:
        respuesta: Respuesta = e["salida"]["respuesta"]
        if respuesta.tipo not in ("error", "sin_datos") and not e.get("desde_memoria"):
            # solo se recuerdan planes cuyo resultado pasó la validación
            self.memoria.guardar_episodio(e["usuario"], e["pregunta"], e["plan"].model_dump(mode="json"), e["firma"])
        return {}

    # --- rutas ---------------------------------------------------------------
    @staticmethod
    def _tras_plan(e: Estado) -> str:
        return {"preferencia": "preferencia", "fuera_de_alcance": "informar"}.get(e["plan"].intencion, "consultar")

    def _tras_validar(self, e: Estado) -> str:
        return "planificar" if e.get("retro") and e.get("planes", 0) < MAX_PLANES else "informar"

    def _construir(self):  # noqa: ANN202
        g = StateGraph(Estado)
        for nombre, fn in [
            ("recordar", self._recordar),
            ("planificar", self._planificar),
            ("consultar", self._consultar),
            ("validar", self._validar),
            ("preferencia", self._preferencia),
            ("informar", self._informar),
            ("memorizar", self._memorizar),
        ]:
            g.add_node(nombre, fn)
        g.add_edge(START, "recordar")
        g.add_edge("recordar", "planificar")
        g.add_conditional_edges("planificar", self._tras_plan, ["preferencia", "informar", "consultar"])
        g.add_edge("consultar", "validar")
        g.add_conditional_edges("validar", self._tras_validar, ["planificar", "informar"])
        g.add_edge("informar", "memorizar")
        g.add_edge("memorizar", END)
        g.add_edge("preferencia", END)
        return g.compile()

    # --- API pública -----------------------------------------------------------
    def preguntar(self, pregunta: str, usuario: str = "demo", presupuesto_usd: float | None = None) -> Resultado:
        pregunta = pregunta.strip()
        if not pregunta:
            raise ValueError("La pregunta está vacía.")
        if len(pregunta) > MAX_PREGUNTA:
            raise ValueError(f"La pregunta supera los {MAX_PREGUNTA} caracteres.")
        presupuesto = presupuesto_usd or self.settings.budget_usd or self.llm.enrutador.presupuesto
        contador = Contador(presupuesto_usd=presupuesto)
        inicio = time.perf_counter()
        e: Estado = self.grafo.invoke(
            {"id": uuid.uuid4().hex[:12], "pregunta": pregunta, "usuario": usuario, "contador": contador}
        )
        salida = e["salida"]
        return Resultado(
            id=e["id"],
            pregunta=pregunta,
            respuesta=salida["respuesta"],
            narrativa=salida["narrativa"],
            informe_md=salida["informe_md"],
            rutas=salida["rutas"],
            graficas=salida["graficas"],
            plan=e["plan"],
            pasos=e.get("resultados", []),
            hallazgos=e.get("hallazgos", []),
            fuentes=[f.cita for f in e["fragmentos"]],
            uso=contador.resumen(),
            desde_memoria=bool(e.get("desde_memoria")),
            latencia_ms=round((time.perf_counter() - inicio) * 1000, 1),
        )
