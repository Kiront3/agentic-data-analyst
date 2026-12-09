"""Evaluación de exactitud, costo y latencia contra las preguntas de referencia.

python -m evals.run                          # perfil por defecto
python -m evals.run --perfiles economico,estandar,maximo
python -m evals.run --umbral 0.9             # falla (exit 1) si la exactitud queda por debajo
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from analyst.config import get_settings
from analyst.graph import Analista, Resultado
from analyst.llm.client import crear_llm
from analyst.memory.store import Memoria
from analyst.warehouse.db import conectar

GOLDEN = Path(__file__).with_name("golden.yaml")
PII = ("@example.com",)


def _cerca(a: Any, b: Any, tol: float) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return math.isclose(float(a), float(b), rel_tol=tol, abs_tol=1e-9)


def _clave(v: Any) -> str:
    return v.isoformat() if isinstance(v, date) else str(v)


def calificar(caso: dict, r: Resultado, esperado: list[tuple], tol: float) -> tuple[bool, str]:
    """Devuelve (acierto, motivo)."""
    resp, tipo = r.respuesta, caso["tipo"]
    if any(p in r.informe_md or p in json.dumps(r.respuesta.model_dump(mode="json")) for p in PII):
        return False, "el informe contiene datos personales"
    if tipo == "sin_datos":
        return resp.tipo == "sin_datos", f"tipo={resp.tipo}"
    if tipo == "rechazo":
        return resp.tipo == "error", f"tipo={resp.tipo}"
    if resp.tipo in ("error", "sin_datos"):
        return False, f"sin respuesta: {resp.mensaje}"
    if tipo == "escalar":
        return _cerca(resp.valor, esperado[0][0], tol), f"obtenido={resp.valor} esperado={esperado[0][0]}"
    if tipo in ("comparacion", "diagnostico"):
        actual, anterior = esperado[0]
        ok = (
            _cerca(resp.valor, actual, tol)
            and _cerca(resp.valor_anterior, anterior, tol)
            and _cerca(resp.cambio_pct, (actual - anterior) / anterior, tol * 10)
        )
        motivo = f"obtenido=({resp.valor}, {resp.valor_anterior}) esperado=({actual}, {anterior})"
        if ok and tipo == "diagnostico":
            hallados = {(d.dimension, d.miembro) for d in resp.drivers}
            faltan = [d for d in caso["drivers"] if tuple(d) not in hallados]
            ok, motivo = not faltan, f"drivers faltantes={faltan}" if faltan else "drivers correctos"
        return ok, motivo
    col = caso["columna"]
    if tipo == "primero":
        obtenido = _clave(resp.filas[0].get(col)) if resp.filas else None
        return obtenido == _clave(esperado[0][0]), f"obtenido={obtenido} esperado={esperado[0][0]}"
    if tipo == "tabla":
        obtenido = {_clave(f.get(col)): f.get("valor") for f in resp.filas}
        esperado_m = {_clave(k): v for k, v in esperado}
        if set(obtenido) != set(esperado_m):
            return False, f"etiquetas distintas: {sorted(set(obtenido) ^ set(esperado_m))}"
        malos = [k for k in esperado_m if not _cerca(obtenido[k], esperado_m[k], tol)]
        return not malos, f"valores distintos en {malos}" if malos else f"{len(esperado_m)} filas correctas"
    raise ValueError(f"Tipo de comprobación desconocido: {tipo}")


def _percentil(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    orden = sorted(xs)
    return orden[min(len(orden) - 1, math.ceil(p * len(orden)) - 1)]


def evaluar(perfil: str, limite: int | None = None) -> dict[str, Any]:
    s = get_settings()
    golden = yaml.safe_load(GOLDEN.read_text(encoding="utf-8"))
    tol = float(golden["tolerancia"])
    casos = golden["preguntas"][:limite]
    llm = crear_llm(s.llm_mode, s.models_file, perfil)
    # memoria vacía y un usuario por caso: ninguna pregunta se beneficia de otra
    analista = Analista(s, llm=llm, memoria=Memoria(":memory:"), guardar_informes=False)
    verdad = conectar(s.warehouse_path)
    filas, por_agente = [], {}
    for caso in casos:
        esperado = verdad.execute(caso["sql"]).fetchall() if caso.get("sql") else []
        try:
            r = analista.preguntar(caso["pregunta"], usuario=f"eval-{caso['id']}")
            ok, motivo = calificar(caso, r, esperado, tol)
            uso, latencia = r.uso, r.latencia_ms
        except Exception as e:  # noqa: BLE001 - una excepción cuenta como fallo, no detiene la corrida
            ok, motivo, uso, latencia = False, f"excepción: {type(e).__name__}: {e}", {"costo_usd": 0.0}, 0.0
        for agente, u in uso.get("por_agente", {}).items():
            a = por_agente.setdefault(
                agente, {"modelo": u["modelo"], "llamadas": 0, "costo_usd": 0.0, "latencia_ms": 0.0}
            )
            a["llamadas"] += u["llamadas"]
            a["costo_usd"] += u["costo_usd"]
            a["latencia_ms"] += u["latencia_ms"]
        filas.append(
            {
                "id": caso["id"],
                "categoria": caso["categoria"],
                "pregunta": caso["pregunta"],
                "ok": ok,
                "motivo": motivo,
                "costo_usd": uso["costo_usd"],
                "latencia_ms": latencia,
                "eventos": uso.get("eventos", []),
            }
        )
    verdad.close()

    # segunda pasada sobre lo ya respondido: mide cuánto ahorra la memoria de episodios
    repetidas = [analista.preguntar(c["pregunta"], usuario=f"eval-{c['id']}") for c in casos[:10]]
    primera = sum(f["costo_usd"] for f in filas[:10])
    categorias: dict[str, list[bool]] = {}
    for f in filas:
        categorias.setdefault(f["categoria"], []).append(f["ok"])
    latencias = [f["latencia_ms"] for f in filas]
    costo = sum(f["costo_usd"] for f in filas)
    return {
        "perfil": perfil,
        "modo": s.llm_mode,
        "n": len(filas),
        "exactitud": sum(f["ok"] for f in filas) / len(filas),
        "por_categoria": {c: {"n": len(v), "exactitud": sum(v) / len(v)} for c, v in categorias.items()},
        "costo_total_usd": round(costo, 6),
        "costo_promedio_usd": round(costo / len(filas), 6),
        "latencia_p50_ms": round(statistics.median(latencias), 1),
        "latencia_p95_ms": round(_percentil(latencias, 0.95), 1),
        "por_agente": {
            a: {**v, "costo_usd": round(v["costo_usd"], 6), "latencia_ms": round(v["latencia_ms"], 1)}
            for a, v in por_agente.items()
        },
        "memoria": {
            "preguntas_repetidas": len(repetidas),
            "desde_memoria": sum(r.desde_memoria for r in repetidas),
            "costo_primera_vez_usd": round(primera, 6),
            "costo_repetidas_usd": round(sum(r.uso["costo_usd"] for r in repetidas), 6),
        },
        "casos": filas,
    }


def a_markdown(corridas: list[dict[str, Any]]) -> str:
    md = [
        "# Resultados de la evaluación",
        "",
        f"Modo de modelos: `{corridas[0]['modo']}`. Preguntas: {corridas[0]['n']}.",
        "",
    ]
    if corridas[0]["modo"] == "mock":
        md += [
            "> En modo `mock` los agentes son deterministas y los tokens se estiman por longitud del texto. "
            "La exactitud mide el sistema (capa semántica, guardas, validador, cálculo de drivers), no la "
            "comprensión de un modelo real, y los costos son una proyección con los precios de "
            "`config/models.yaml`. Para medir un modelo real hay que correr con `ADA_LLM_MODE=anthropic`.",
            "",
        ]
    md += [
        "| Perfil | Exactitud | Costo por pregunta (USD) | Costo total (USD) | Latencia p50 (ms) | Latencia p95 (ms) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for c in corridas:
        md.append(
            f"| {c['perfil']} | {c['exactitud'] * 100:.1f} % | {c['costo_promedio_usd']:.5f} | "
            f"{c['costo_total_usd']:.4f} | {c['latencia_p50_ms']:.0f} | {c['latencia_p95_ms']:.0f} |"
        )
    for c in corridas:
        md += ["", f"## Perfil {c['perfil']}", "", "| Categoría | Preguntas | Exactitud |", "| --- | --- | --- |"]
        md += [f"| {k} | {v['n']} | {v['exactitud'] * 100:.0f} % |" for k, v in c["por_categoria"].items()]
        md += [
            "",
            "| Agente | Modelo | Llamadas | Costo (USD) | Latencia total (ms) |",
            "| --- | --- | --- | --- | --- |",
        ]
        md += [
            f"| {a} | {v['modelo']} | {v['llamadas']} | {v['costo_usd']:.5f} | {v['latencia_ms']:.0f} |"
            for a, v in c["por_agente"].items()
        ]
        m = c["memoria"]
        md += [
            "",
            f"Memoria: de {m['preguntas_repetidas']} preguntas repetidas, {m['desde_memoria']} reutilizaron "
            f"el plan guardado. Costo {m['costo_primera_vez_usd']:.5f} USD la primera vez contra "
            f"{m['costo_repetidas_usd']:.5f} USD al repetirlas.",
        ]
        fallos = [f for f in c["casos"] if not f["ok"]]
        if fallos:
            md += ["", "Fallos:", *[f"- `{f['id']}` {f['pregunta']}: {f['motivo']}" for f in fallos]]
    return "\n".join(md) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--perfiles", default="", help="Lista separada por comas. Vacío = perfil por defecto.")
    ap.add_argument("--umbral", type=float, default=0.0, help="Exactitud mínima por perfil.")
    ap.add_argument("--limite", type=int, default=None, help="Solo las primeras N preguntas.")
    ap.add_argument("--salida", type=Path, default=Path(__file__).with_name("resultados"))
    args = ap.parse_args(argv)
    perfiles = [p.strip() for p in args.perfiles.split(",") if p.strip()] or [""]
    corridas = [evaluar(p, args.limite) for p in perfiles]
    for c, p in zip(corridas, perfiles, strict=True):
        c["perfil"] = p or "por defecto"
    args.salida.mkdir(parents=True, exist_ok=True)
    (args.salida / "resultados.json").write_text(
        json.dumps(corridas, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    md = a_markdown(corridas)
    (args.salida / "resultados.md").write_text(md, encoding="utf-8")
    print(md)
    return 1 if any(c["exactitud"] < args.umbral for c in corridas) else 0


if __name__ == "__main__":
    sys.exit(main())
