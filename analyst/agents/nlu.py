"""Planificador determinista (modo mock): español -> Plan sobre la capa semántica.

No pretende entender cualquier frase: cubre las formas habituales de preguntar
por una métrica, un periodo, un desglose, una comparación o un "por qué". Es lo
que permite correr y evaluar todo el sistema sin API keys; en modo `anthropic`
esta función solo se usa como respaldo si el modelo falla.
"""

from __future__ import annotations

import calendar
import re
import zlib
from datetime import date, timedelta

from analyst.models import Paso, Periodo, Plan, QuerySpec
from analyst.semantic.layer import CapaSemantica
from analyst.text import normalizar

MESES = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}
NOMBRE_MES = {v: k for k, v in MESES.items() if k != "setiembre"}
ORDINALES = {
    "primer": 1,
    "primero": 1,
    "1er": 1,
    "segundo": 2,
    "2do": 2,
    "tercer": 3,
    "tercero": 3,
    "3er": 3,
    "cuarto": 4,
    "4to": 4,
}
NUMEROS = {"dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10}

ALIAS_VALORES = {
    "canal": {
        "en linea": "en_linea",
        "en_linea": "en_linea",
        "online": "en_linea",
        "ecommerce": "en_linea",
        "tienda": "tienda",
        "tiendas": "tienda",
        "tienda fisica": "tienda",
        "mayoreo": "mayoreo",
    },
    "canal_marketing": {
        "paid search": "paid_search",
        "paid_search": "paid_search",
        "busqueda pagada": "paid_search",
        "social": "social",
        "redes sociales": "social",
        "email": "email",
        "correo": "email",
        "tv": "tv",
        "television": "tv",
    },
    "segmento": {
        "consumidor": "consumidor",
        "consumidores": "consumidor",
        "pyme": "pyme",
        "pymes": "pyme",
        "corporativo": "corporativo",
        "corporativos": "corporativo",
    },
}
SUSTANTIVOS_DIM = {
    "region": r"\bregion(es)?\b",
    "categoria": r"\bcategorias?\b",
    "segmento": r"\bsegmentos?\b",
    "producto": r"\bproductos?\b",
    "canal_marketing": r"\bcanal(es)? de (marketing|publicidad)\b",
    "canal": r"\bcanal(es)?\b",
    "mes": r"\b(por mes|mensual(es|mente)?|mes a mes|cada mes|tendencia|evolucion|evoluciono)\b",
}
RE_PREFERENCIA = r"\b(recuerda que|recuerda|de ahora en adelante|a partir de ahora|en adelante)\b"
RE_DIAGNOSTICO = r"\b(por que|a que se debe|a que se debio|que explica|que causo|causas?|razon(es)?)\b"
RE_COMPARA = (
    r"\b(vs\.?|versus|contra|compar\w*|respecto a|respecto al|frente a|crecimiento|crecio|crecieron|"
    r"cambio|cambiaron|variacion|bajo|bajaron|subio|subieron|cayo|cayeron|aumento|aumentaron|"
    r"disminuyo|disminuyeron|diferencia)\b"
)
RE_BAJA = r"\b(bajo|bajaron|cayo|cayeron|disminuyo|disminuyeron|caida|baja|peor|menos|menor)\b"
RE_INTERANUAL = (
    r"\b(mismo (mes|periodo|trimestre) del ano (pasado|anterior)|interanual|ano contra ano|"
    r"(respecto al?|vs\.?|contra|frente al?|que) (el )?ano (anterior|pasado))\b"
)


def _mes(anio: int, mes: int) -> Periodo:
    return Periodo(
        inicio=date(anio, mes, 1),
        fin=date(anio, mes, calendar.monthrange(anio, mes)[1]),
        etiqueta=f"{NOMBRE_MES[mes]} de {anio}",
    )


def _rango_meses(anio: int, m1: int, m2: int, etiqueta: str) -> Periodo:
    return Periodo(inicio=date(anio, m1, 1), fin=date(anio, m2, calendar.monthrange(anio, m2)[1]), etiqueta=etiqueta)


def _sumar_meses(d: date, n: int) -> date:
    total = d.year * 12 + d.month - 1 + n
    return date(total // 12, total % 12 + 1, 1)


def periodo_anterior(p: Periodo, interanual: bool = False) -> Periodo:
    """Periodo de comparación: un año antes, o el periodo inmediato anterior del mismo tamaño."""
    if interanual:
        fin_dia = min(p.fin.day, calendar.monthrange(p.fin.year - 1, p.fin.month)[1])
        return Periodo(
            inicio=p.inicio.replace(year=p.inicio.year - 1),
            fin=date(p.fin.year - 1, p.fin.month, fin_dia),
            etiqueta=f"{p.etiqueta} (año anterior)",
        )
    meses_completos = p.inicio.day == 1 and p.fin.day == calendar.monthrange(p.fin.year, p.fin.month)[1]
    if meses_completos:
        n = (p.fin.year - p.inicio.year) * 12 + p.fin.month - p.inicio.month + 1
        ini = _sumar_meses(p.inicio, -n)
        fin = p.inicio - timedelta(days=1)
        etiqueta = f"{NOMBRE_MES[ini.month]} de {ini.year}" if n == 1 else f"{ini} a {fin}"
        return Periodo(inicio=ini, fin=fin, etiqueta=etiqueta)
    dias = p.dias()
    return Periodo(
        inicio=p.inicio - timedelta(days=dias), fin=p.inicio - timedelta(days=1), etiqueta=f"{dias} días previos"
    )


def extraer_periodos(q: str, hoy: date) -> list[Periodo]:
    """Periodos mencionados, en el orden en que aparecen. `q` ya viene normalizado."""
    encontrados: list[tuple[int, Periodo]] = []
    ocupado = [False] * len(q)

    def tomar(m: re.Match, p: Periodo) -> None:
        if any(ocupado[m.start() : m.end()]):
            return
        for i in range(m.start(), m.end()):
            ocupado[i] = True
        encontrados.append((m.start(), p))

    def anio_por_defecto(mes_fin: int) -> int:
        return hoy.year if mes_fin <= hoy.month else hoy.year - 1

    anio = r"(?:\s+(?:de|del)?\s*(20\d\d))?"
    for m in re.finditer(rf"\b({'|'.join(ORDINALES)})\s+trimestre{anio}", q):
        t = ORDINALES[m.group(1)]
        a = int(m.group(2)) if m.group(2) else anio_por_defecto(t * 3)
        tomar(m, _rango_meses(a, t * 3 - 2, t * 3, f"T{t} de {a}"))
    for m in re.finditer(rf"\b[tq]([1-4])\b{anio}", q):
        t = int(m.group(1))
        a = int(m.group(2)) if m.group(2) else anio_por_defecto(t * 3)
        tomar(m, _rango_meses(a, t * 3 - 2, t * 3, f"T{t} de {a}"))
    for m in re.finditer(rf"\b(primer|segundo)\s+semestre{anio}", q):
        s = ORDINALES[m.group(1)]
        a = int(m.group(2)) if m.group(2) else anio_por_defecto(s * 6)
        tomar(m, _rango_meses(a, s * 6 - 5, s * 6, f"S{s} de {a}"))
    for m in re.finditer(rf"\b({'|'.join(MESES)}){anio}", q):
        mes = MESES[m.group(1)]
        tomar(m, _mes(int(m.group(2)) if m.group(2) else anio_por_defecto(mes), mes))
    for m in re.finditer(r"\bultimos\s+(\d+|" + "|".join(NUMEROS) + r")\s+meses\b", q):
        n = int(m.group(1)) if m.group(1).isdigit() else NUMEROS[m.group(1)]
        ini = _sumar_meses(hoy.replace(day=1), -(n - 1))
        tomar(m, Periodo(inicio=ini, fin=hoy, etiqueta=f"últimos {n} meses"))
    for m in re.finditer(r"\b(mes pasado|mes anterior)\b", q):
        ini = _sumar_meses(hoy.replace(day=1), -1)
        tomar(m, _mes(ini.year, ini.month))
    for m in re.finditer(r"\b(este mes|ultimo mes|mes actual)\b", q):
        tomar(m, _mes(hoy.year, hoy.month))
    for m in re.finditer(r"\b(este ano|ano en curso|lo que va del ano|ano actual)\b", q):
        tomar(m, Periodo(inicio=date(hoy.year, 1, 1), fin=hoy, etiqueta=f"{hoy.year} a la fecha"))
    for m in re.finditer(r"\b(ano pasado|ano anterior)\b", q):
        tomar(m, _rango_meses(hoy.year - 1, 1, 12, str(hoy.year - 1)))
    for m in re.finditer(r"\b(20\d\d)\b", q):
        a = int(m.group(1))
        tomar(m, _rango_meses(a, 1, 12, str(a)))
    return [p for _, p in sorted(encontrados, key=lambda x: x[0])]


def _detectar_metrica(q: str, capa: CapaSemantica, alias: dict[str, str]) -> str | None:
    mejor: tuple[int, int, str] | None = None  # (largo, -posición, métrica)
    for m in capa.metricas.values():
        for s in m.sinonimos:
            hit = re.search(rf"\b{re.escape(normalizar(s))}\b", q)
            if hit:
                cand = (len(s), -hit.start(), m.nombre)
                if mejor is None or cand > mejor:
                    mejor = cand
    for termino, metrica in alias.items():
        hit = re.search(rf"\b{re.escape(termino)}\b", q)
        # la preferencia del usuario gana salvo que haya pedido algo más específico
        if hit and metrica in capa.metricas and (mejor is None or len(termino) >= mejor[0]):
            return metrica
    return mejor[2] if mejor else None


def _detectar_filtros_y_dims(q: str, capa: CapaSemantica, metrica: str) -> tuple[list[str], dict[str, str]]:
    disponibles = capa.dimensiones_de(metrica)
    filtros: dict[str, str] = {}
    for dim, valores in capa.valores.items():
        if dim not in disponibles:
            continue
        candidatos = {normalizar(v): v for v in valores}
        candidatos.update(ALIAS_VALORES.get(dim, {}))
        for texto, valor in sorted(candidatos.items(), key=lambda kv: -len(kv[0])):
            if re.search(rf"\b{re.escape(texto)}\b", q):
                filtros[dim] = valor
                break
    dims: list[str] = []
    resto = q
    for dim, patron in SUSTANTIVOS_DIM.items():
        if not re.search(patron, resto):
            continue
        resto = re.sub(patron, " ", resto)
        if dim == "canal" and "canal" not in disponibles and "canal_marketing" in disponibles:
            dim = "canal_marketing"
        if dim in disponibles and dim not in filtros and dim not in dims:
            dims.append(dim)
    return dims, filtros


def _detectar_preferencia(q: str, capa: CapaSemantica) -> dict[str, str] | None:
    if not re.search(RE_PREFERENCIA, q):
        return None
    m = re.search(
        r"cuando (?:diga|digo|hable de|pregunte por|escriba) (\w+).*?"
        r"(?:me refiero a|quiero decir|significa|es)\s+(.+)",
        q,
    )
    if m:
        metrica = _detectar_metrica(m.group(2), capa, {})
        if metrica:
            return {"tipo": "alias_metrica", "termino": m.group(1), "valor": metrica}
    m = re.search(r"\ben (miles|millones)\b", q)
    if m:
        return {"tipo": "unidades", "termino": "montos", "valor": m.group(1)}
    return {"tipo": "nota", "termino": str(zlib.crc32(q.encode())), "valor": q}


def planear(pregunta: str, capa: CapaSemantica, hoy: date, preferencias: list[dict[str, str]]) -> Plan:
    q = normalizar(pregunta)
    q = re.sub(r"[¿?¡!,;:()\"]", " ", q)
    # una orden SQL incrustada en la pregunta no es contenido: se descarta antes de interpretar
    q = re.sub(
        r"\b(?:drop|truncate|alter|create)\s+table\s+\w+|\bdelete\s+from\s+\w+|"
        r"\b(?:insert\s+into|update)\s+\w+",
        " ",
        q,
    )
    q = re.sub(r"\s+", " ", q).strip()

    pref = _detectar_preferencia(q, capa)
    if pref:
        return Plan(intencion="preferencia", preferencia=pref, razonamiento="El usuario pidió recordar algo.")

    alias = {p["termino"]: p["valor"] for p in preferencias if p.get("tipo") == "alias_metrica"}
    diagnostico = bool(re.search(RE_DIAGNOSTICO, q))
    metrica = _detectar_metrica(q, capa, alias) or ("ventas_netas" if diagnostico else None)
    if metrica is None:
        return Plan(
            intencion="fuera_de_alcance", razonamiento="No identifiqué ninguna métrica del catálogo en la pregunta."
        )

    interanual = bool(re.search(RE_INTERANUAL, q))
    q_periodos = re.sub(RE_INTERANUAL, " ", q)
    periodos = extraer_periodos(q_periodos, hoy)
    compara = interanual or bool(re.search(RE_COMPARA, q)) or diagnostico
    dims, filtros = _detectar_filtros_y_dims(q_periodos, capa, metrica)

    periodo = comparar = None
    if len(periodos) >= 2 and compara:
        a, b = sorted(periodos[:2], key=lambda p: p.inicio)
        periodo, comparar = b, a
    elif periodos:
        periodo = periodos[0]
        if compara:
            comparar = periodo_anterior(periodo, interanual)
    elif diagnostico:
        periodo = _mes(hoy.year, hoy.month)
        comparar = periodo_anterior(periodo, interanual)

    baja = bool(re.search(RE_BAJA, q))
    limite = None
    m = re.search(r"\b(?:top|los|las|principales|mejores|peores)\s+(\d+|" + "|".join(NUMEROS) + r")\b", q)
    if m and dims:
        limite = int(m.group(1)) if m.group(1).isdigit() else NUMEROS[m.group(1)]
    elif "producto" in dims:
        limite = 10

    if diagnostico:
        return _plan_diagnostico(capa, metrica, filtros, periodo, comparar, baja)

    orden = "asc" if baja else "desc"
    if "mes" in dims:
        intencion, orden = "tendencia", "dimension"
    elif comparar:
        intencion = "comparacion"
    elif dims:
        intencion = "desglose"
    else:
        intencion = "valor"
    spec = QuerySpec(
        metrica=metrica,
        dimensiones=dims,
        filtros=filtros,
        periodo=periodo,
        comparar_con=comparar,
        orden=orden,
        limite=limite,
    )
    etiqueta = capa.metricas[metrica].etiqueta
    return Plan(
        intencion=intencion,
        pasos=[Paso(id="p1", proposito=_proposito(etiqueta, spec), spec=spec)],
        razonamiento=f"Métrica {metrica}; desglose {dims or 'ninguno'}; filtros {filtros or 'ninguno'}.",
    )


def _proposito(etiqueta: str, spec: QuerySpec) -> str:
    partes = [etiqueta]
    if spec.dimensiones:
        partes.append("por " + " y ".join(spec.dimensiones))
    if spec.filtros:
        partes.append("(" + ", ".join(f"{k}: {v}" for k, v in spec.filtros.items()) + ")")
    if spec.periodo:
        partes.append(f"en {spec.periodo.etiqueta or spec.periodo.inicio}")
    if spec.comparar_con:
        partes.append(f"contra {spec.comparar_con.etiqueta or spec.comparar_con.inicio}")
    return " ".join(partes)


def _plan_diagnostico(
    capa: CapaSemantica,
    metrica: str,
    filtros: dict[str, str],
    periodo: Periodo | None,
    comparar: Periodo | None,
    baja: bool,
) -> Plan:
    """Un 'por qué' se responde descomponiendo el cambio por cada dimensión y revisando causas conocidas."""
    orden = "asc" if baja else "desc"
    etiqueta = capa.metricas[metrica].etiqueta
    base = {"metrica": metrica, "filtros": filtros, "periodo": periodo, "comparar_con": comparar}
    pasos = [Paso(id="total", proposito=_proposito(etiqueta, QuerySpec(**base)), spec=QuerySpec(**base))]
    for dim in capa.dimensiones_de(metrica):
        if dim in ("mes", "producto") or dim in filtros:
            continue
        spec = QuerySpec(**base, dimensiones=[dim], orden=orden)
        pasos.append(Paso(id=f"por_{dim}", proposito=_proposito(etiqueta, spec), spec=spec))
    if capa.metricas[metrica].base == "ventas":
        cruce = QuerySpec(
            **base, dimensiones=[d for d in ("region", "categoria") if d not in filtros], orden=orden, limite=5
        )
        if cruce.dimensiones:
            pasos.append(
                Paso(id="cruce", proposito="Combinaciones de región y categoría que más cambiaron", spec=cruce)
            )
        mkt = QuerySpec(
            metrica="gasto_marketing",
            dimensiones=["canal_marketing"],
            periodo=periodo,
            comparar_con=comparar,
            orden=orden,
        )
        pasos.append(Paso(id="marketing", proposito="Gasto en marketing por canal: ¿cambió la inversión?", spec=mkt))
        f_stock = {k: v for k, v in filtros.items() if k in capa.dimensiones_de("dias_quiebre")}
        stock = QuerySpec(
            metrica="dias_quiebre",
            dimensiones=["region", "categoria"],
            filtros=f_stock,
            periodo=periodo,
            comparar_con=comparar,
            orden="desc",
            limite=10,
        )
        pasos.append(Paso(id="stock", proposito="Quiebres de stock por región y categoría", spec=stock))
    return Plan(
        intencion="diagnostico",
        pasos=pasos,
        razonamiento="Descompongo el cambio por dimensión y reviso marketing e inventario.",
    )
