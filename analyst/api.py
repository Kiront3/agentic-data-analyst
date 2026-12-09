"""API HTTP del analista."""

from __future__ import annotations

import hmac
import re
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from analyst.config import get_settings
from analyst.graph import MAX_PREGUNTA, Analista
from analyst.llm.client import crear_llm

_analistas: dict[str, Analista] = {}


def _analista(perfil: str = "") -> Analista:
    s = get_settings()
    clave = perfil or s.profile
    if clave not in _analistas:
        _analistas[clave] = Analista(s, llm=crear_llm(s.llm_mode, s.models_file, clave))
    return _analistas[clave]


@asynccontextmanager
async def lifespan(_: FastAPI):  # noqa: ANN201
    _analista()  # falla al arrancar si falta el warehouse, no en la primera pregunta
    yield
    _analistas.clear()


app = FastAPI(title="Analista de datos multiagente", version="0.1.0", lifespan=lifespan)


def autenticar(authorization: str = Header(default="")) -> None:
    token = get_settings().api_token
    if token and not hmac.compare_digest(authorization, f"Bearer {token}"):
        raise HTTPException(status_code=401, detail="Token inválido.")


class Pregunta(BaseModel):
    pregunta: str = Field(min_length=1, max_length=MAX_PREGUNTA)
    usuario: str = Field(default="demo", pattern=r"^[\w.@-]{1,64}$")
    perfil: str = Field(default="", pattern=r"^\w{0,32}$")
    presupuesto_usd: float | None = Field(default=None, gt=0, le=5)


@app.get("/health")
def health() -> dict[str, Any]:
    a = _analista()
    return {"ok": True, "modo": a.settings.llm_mode, "perfil": a.llm.enrutador.perfil, "datos_hasta": str(a.hoy)}


@app.post("/ask", dependencies=[Depends(autenticar)])
def ask(p: Pregunta) -> dict[str, Any]:
    try:
        analista = _analista(p.perfil)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    r = analista.preguntar(p.pregunta, usuario=p.usuario, presupuesto_usd=p.presupuesto_usd)
    cuerpo = r.model_dump(mode="json", exclude={"rutas", "graficas"})
    cuerpo["informe_url"] = f"/reports/{r.id}/informe.html" if r.rutas else None
    return cuerpo


@app.get("/reports/{rid}/{archivo}", dependencies=[Depends(autenticar)])
def report(rid: str, archivo: str) -> FileResponse:
    if not re.fullmatch(r"[0-9a-f]{12}", rid) or not re.fullmatch(r"[\w-]+\.(html|md|png)", archivo):
        raise HTTPException(status_code=404)
    ruta = get_settings().reports_dir / rid / archivo
    if not ruta.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(ruta)


@app.delete("/memory/{usuario}", dependencies=[Depends(autenticar)])
def forget(usuario: str) -> dict[str, int]:
    return {"borrados": _analista().memoria.olvidar(usuario)}
