from datetime import date

from analyst.agents import validator
from analyst.agents.reporter import numeros_sin_respaldo
from analyst.llm.client import Contador
from analyst.models import Narrativa, Periodo, Plan, QuerySpec, ResultadoPaso

MAR = Periodo(inicio=date(2026, 3, 1), fin=date(2026, 3, 31), etiqueta="marzo de 2026")


def _paso(filas, columnas=("region", "valor"), **spec):
    s = QuerySpec(metrica="ventas_netas", dimensiones=["region"], periodo=MAR, **spec)
    return ResultadoPaso(id="p1", proposito="x", sql="", columnas=list(columnas), filas=filas, ms=1, spec=s)


def _validar(analista, paso):
    plan = Plan(intencion="desglose")
    return validator.validar(
        "x", plan, [paso], wh=analista.wh, capa=analista.capa, llm=analista.llm, contador=Contador(1.0)
    )


def test_detecta_desglose_que_no_concilia(analista):
    bueno = analista.wh.run(analista.capa.compilar(_paso([]).spec))
    ok = _validar(analista, _paso(bueno.filas))
    assert all(h.ok for h in ok)
    manipulado = [[r, v * 1.1] for r, v in bueno.filas]
    h = _validar(analista, _paso(manipulado))
    assert any(x.regla == "conciliacion" and not x.ok for x in h)


def test_detecta_negativos_y_vacios(analista):
    assert any(x.regla == "signo" and not x.ok for x in _validar(analista, _paso([["Norte", -5.0]])))
    assert any(x.regla == "filas" and not x.ok for x in _validar(analista, _paso([])))


def test_error_de_ejecucion_es_hallazgo(analista):
    p = _paso([])
    p.error = "SQLError: boom"
    assert [x.regla for x in _validar(analista, p)] == ["ejecucion"]


def test_anclaje_de_cifras():
    r = ResultadoPaso(
        id="p1", proposito="x", sql="", columnas=["valor", "cambio_pct"], filas=[[19594411.1, -0.1197]], ms=1
    )
    assert numeros_sin_respaldo("Vendimos $19.59 millones, una caída de 12.0 %.", [r]) == []
    assert numeros_sin_respaldo("Vendimos $19,594,411 en marzo de 2026.", [r], extra="marzo de 2026") == []
    assert numeros_sin_respaldo("Vendimos $21.3 millones.", [r]) == [21.3]
    assert numeros_sin_respaldo("La caída fue de 35 %.", [r]) == [35.0]


def test_redaccion_con_cifras_inventadas_se_descarta(analista):
    from analyst.llm.client import Proveedor

    class Inventor(Proveedor):
        def generar(self, asignacion, sistema, prompt, esquema, mock):
            if esquema is Narrativa:
                return Narrativa(titulo="t", resumen="Las ventas fueron de $999.9 millones."), 10, 10
            return mock(), 10, 10

    analista.llm.proveedor = Inventor()
    r = analista.preguntar("¿Cuánto vendimos en marzo de 2026?")
    assert "999.9" not in r.informe_md
    assert any("sin respaldo" in e for e in r.uso["eventos"])
