"""Genera un data warehouse sintético de una cadena minorista mexicana.

Los datos son deterministas (semilla fija) y llevan una historia sembrada para
que el análisis tenga algo real que encontrar: en marzo de 2026 las ventas caen
por dos causas medibles.

1. Quiebre de stock de Electrónica en la región Norte (3 al 27 de marzo).
2. Recorte del 60 % en el gasto de paid_search, que baja los pedidos en línea.
"""

from __future__ import annotations

import csv
import math
import random
import tempfile
from datetime import date, timedelta
from pathlib import Path

import duckdb

SEED = 20261209
START = date(2025, 1, 1)
END = date(2026, 6, 30)

REGIONES = {"Norte": 0.22, "Centro": 0.34, "Occidente": 0.18, "Bajío": 0.14, "Sur": 0.12}
CANALES = {"tienda": 0.50, "en_linea": 0.35, "mayoreo": 0.15}
SEGMENTOS = {"consumidor": 0.72, "pyme": 0.20, "corporativo": 0.08}
CATEGORIAS = {
    "Electrónica": (0.20, 1800.0, 9500.0),
    "Hogar": (0.22, 250.0, 2400.0),
    "Ropa": (0.24, 180.0, 1200.0),
    "Deportes": (0.14, 220.0, 2800.0),
    "Juguetes": (0.10, 120.0, 900.0),
    "Belleza": (0.10, 90.0, 750.0),
}
CANALES_MKT = {"paid_search": 42000.0, "social": 26000.0, "email": 6000.0, "tv": 18000.0}

QUIEBRE_INICIO = date(2026, 3, 3)
QUIEBRE_FIN = date(2026, 3, 27)
RECORTE_INICIO = date(2026, 3, 1)
RECORTE_FIN = date(2026, 3, 31)

NOMBRES = ["Ana", "Luis", "María", "Jorge", "Sofía", "Carlos", "Valeria", "Diego", "Fernanda", "Raúl"]
APELLIDOS = ["García", "Hernández", "López", "Martínez", "Ramírez", "Torres", "Flores", "Vázquez"]

SCHEMA = """
CREATE TABLE clientes (
    cliente_id INTEGER PRIMARY KEY, nombre VARCHAR, email VARCHAR,
    segmento VARCHAR, region VARCHAR, fecha_alta DATE);
CREATE TABLE productos (
    producto_id INTEGER PRIMARY KEY, nombre VARCHAR, categoria VARCHAR,
    costo_unitario DOUBLE, precio_lista DOUBLE);
CREATE TABLE pedidos (
    pedido_id INTEGER PRIMARY KEY, fecha DATE, cliente_id INTEGER,
    canal VARCHAR, region VARCHAR, estatus VARCHAR);
CREATE TABLE pedido_lineas (
    pedido_id INTEGER, producto_id INTEGER, cantidad INTEGER,
    precio_unitario DOUBLE, descuento DOUBLE);
CREATE TABLE gasto_marketing (fecha DATE, canal_marketing VARCHAR, monto DOUBLE);
CREATE TABLE quiebres_stock (producto_id INTEGER, region VARCHAR, fecha DATE);
"""


def _pick(rng: random.Random, weights: dict[str, float]) -> str:
    return rng.choices(list(weights), weights=list(weights.values()), k=1)[0]


def _estacionalidad(d: date) -> float:
    mensual = {
        1: 0.86,
        2: 0.92,
        3: 0.97,
        4: 0.98,
        5: 1.04,
        6: 1.0,
        7: 0.97,
        8: 0.98,
        9: 0.96,
        10: 1.0,
        11: 1.22,
        12: 1.38,
    }[d.month]
    semanal = [0.92, 0.9, 0.94, 0.98, 1.12, 1.22, 1.0][d.weekday()]
    meses = (d.year - START.year) * 12 + d.month - START.month
    return mensual * semanal * (1 + 0.008 * meses)


def build(path: Path, pedidos_por_dia: int = 110) -> dict[str, int]:
    rng = random.Random(SEED)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()

    productos = []
    pid = 1
    for cat, (_, lo, hi) in CATEGORIAS.items():
        for i in range(10):
            precio = round(math.exp(rng.uniform(math.log(lo), math.log(hi))), -1)
            costo = round(precio * rng.uniform(0.48, 0.72), 2)
            productos.append((pid, f"{cat} {i + 1:02d}", cat, costo, precio))
            pid += 1
    por_categoria: dict[str, list[tuple]] = {}
    for p in productos:
        por_categoria.setdefault(p[2], []).append(p)
    pesos_cat = {c: v[0] for c, v in CATEGORIAS.items()}

    clientes = []
    for cid in range(1, 4001):
        nombre = f"{rng.choice(NOMBRES)} {rng.choice(APELLIDOS)}"
        alta = START - timedelta(days=rng.randint(0, 900))
        clientes.append((cid, nombre, f"cliente{cid}@example.com", _pick(rng, SEGMENTOS), _pick(rng, REGIONES), alta))
    clientes_region: dict[str, list[int]] = {}
    for c in clientes:
        clientes_region.setdefault(c[4], []).append(c[0])

    pedidos, lineas, marketing, quiebres = [], [], [], []
    oid = 1
    d = START
    while d <= END:
        recorte = RECORTE_INICIO <= d <= RECORTE_FIN
        for canal_mkt, base in CANALES_MKT.items():
            monto = base * rng.uniform(0.9, 1.1) * (1.25 if d.month in (11, 12) else 1.0)
            if recorte and canal_mkt == "paid_search":
                monto *= 0.40
            marketing.append((d, canal_mkt, round(monto, 2)))

        en_quiebre = QUIEBRE_INICIO <= d <= QUIEBRE_FIN
        if en_quiebre:
            quiebres.extend((p[0], "Norte", d) for p in por_categoria["Electrónica"])

        n = int(rng.gauss(pedidos_por_dia * _estacionalidad(d), 6))
        for _ in range(max(n, 0)):
            canal = _pick(rng, CANALES)
            if recorte and canal == "en_linea" and rng.random() < 0.30:
                continue  # pedido en línea que no ocurrió por el recorte de paid_search
            region = _pick(rng, REGIONES)
            items = []
            for _ in range(rng.choices([1, 2, 3, 4], weights=[45, 30, 17, 8])[0]):
                cat = _pick(rng, pesos_cat)
                if en_quiebre and region == "Norte" and cat == "Electrónica":
                    continue  # venta perdida por quiebre de stock
                prod = rng.choice(por_categoria[cat])
                cantidad = rng.choices([1, 2, 3, 6, 12], weights=[60, 22, 10, 5, 3])[0]
                if canal == "mayoreo":
                    cantidad *= 2
                    descuento = rng.choice([0.08, 0.10, 0.15])
                else:
                    descuento = rng.choices([0.0, 0.05, 0.10, 0.20], weights=[62, 18, 14, 6])[0]
                items.append((oid, prod[0], cantidad, prod[4], descuento))
            if not items:
                continue
            estatus = rng.choices(["completada", "cancelada", "devuelta"], weights=[92, 5, 3])[0]
            pedidos.append((oid, d, rng.choice(clientes_region[region]), canal, region, estatus))
            lineas.extend(items)
            oid += 1
        d += timedelta(days=1)

    tablas = [
        ("clientes", clientes),
        ("productos", productos),
        ("pedidos", pedidos),
        ("pedido_lineas", lineas),
        ("gasto_marketing", marketing),
        ("quiebres_stock", quiebres),
    ]
    con = duckdb.connect(str(path))
    try:
        con.execute(SCHEMA)
        with tempfile.TemporaryDirectory() as tmp:
            for tabla, filas in tablas:
                archivo = Path(tmp) / f"{tabla}.csv"
                with archivo.open("w", newline="", encoding="utf-8") as fh:
                    csv.writer(fh).writerows(filas)
                # carga masiva: executemany fila por fila tarda minutos
                con.execute(f"COPY {tabla} FROM '{archivo.as_posix()}' (FORMAT csv, HEADER false)")
        con.execute("CHECKPOINT")
    finally:
        con.close()
    return {
        "clientes": len(clientes),
        "productos": len(productos),
        "pedidos": len(pedidos),
        "pedido_lineas": len(lineas),
        "gasto_marketing": len(marketing),
        "quiebres_stock": len(quiebres),
    }
