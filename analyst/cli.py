"""Línea de comandos: analyst seed | ask | eval | serve | forget."""

from __future__ import annotations

import argparse
import json
import sys

from analyst.config import get_settings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="analyst", description="Analista de datos multiagente")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed", help="Genera el data warehouse de ejemplo")
    ask = sub.add_parser("ask", help="Hace una pregunta")
    ask.add_argument("pregunta")
    ask.add_argument("--usuario", default="demo")
    ask.add_argument("--perfil", default="")
    ask.add_argument("--json", action="store_true", help="Imprime la respuesta estructurada")
    ev = sub.add_parser("eval", help="Corre las evaluaciones")
    ev.add_argument("resto", nargs=argparse.REMAINDER)
    srv = sub.add_parser("serve", help="Levanta la API")
    srv.add_argument("--host", default="127.0.0.1")
    srv.add_argument("--port", type=int, default=8000)
    fg = sub.add_parser("forget", help="Borra la memoria de un usuario")
    fg.add_argument("--usuario", default="demo")
    args = ap.parse_args(argv)
    s = get_settings()

    if args.cmd == "seed":
        from analyst.warehouse.generate import build

        conteos = build(s.warehouse_path)
        print(f"Warehouse listo en {s.warehouse_path}")
        for tabla, n in conteos.items():
            print(f"  {tabla}: {n:,} filas")
        return 0
    if args.cmd == "eval":
        from evals.run import main as eval_main

        return eval_main(args.resto)
    if args.cmd == "serve":
        import uvicorn

        uvicorn.run("analyst.api:app", host=args.host, port=args.port)
        return 0
    if args.cmd == "forget":
        from analyst.memory.store import Memoria

        print(f"Recuerdos borrados: {Memoria(s.memory_path).olvidar(args.usuario)}")
        return 0

    from analyst.graph import Analista
    from analyst.llm.client import crear_llm

    analista = Analista(s, llm=crear_llm(s.llm_mode, s.models_file, args.perfil or s.profile))
    r = analista.preguntar(args.pregunta, usuario=args.usuario)
    if args.json:
        print(json.dumps(r.model_dump(mode="json", exclude={"informe_md"}), indent=2, ensure_ascii=False))
        return 0
    print(r.informe_md)
    u = r.uso
    print("---")
    print(
        f"Costo: {u['costo_usd']:.5f} USD de {u['presupuesto_usd']:.2f} · {u['llamadas']} llamadas a modelos · "
        f"{r.latencia_ms:.0f} ms" + (" · plan desde memoria" if r.desde_memoria else "")
    )
    for agente, a in u["por_agente"].items():
        print(
            f"  {agente}: {a['modelo']}, {a['tokens_entrada']}+{a['tokens_salida']} tokens, "
            f"{a['costo_usd']:.5f} USD, {a['latencia_ms']:.0f} ms"
        )
    for evento in u["eventos"]:
        print(f"  aviso: {evento}")
    if r.rutas:
        print(f"Informe: {r.rutas['html']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
