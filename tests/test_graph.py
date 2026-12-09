import pytest

from analyst.models import Paso, Plan, QuerySpec


def test_valor_coincide_con_sql_independiente(analista):
    r = analista.preguntar("¿Cuánto vendimos en marzo de 2026?")
    esperado = analista.wh.trusted_scalar(
        "SELECT SUM(l.cantidad * l.precio_unitario * (1 - l.descuento)) FROM pedidos p "
        "JOIN pedido_lineas l USING (pedido_id) WHERE p.estatus = 'completada' "
        "AND p.fecha BETWEEN '2026-03-01' AND '2026-03-31'"
    )
    assert r.respuesta.tipo == "escalar"
    assert r.respuesta.valor == pytest.approx(esperado)
    assert all(h.ok for h in r.hallazgos)
    assert {"planificador", "validador", "reportero"} <= set(r.uso["por_agente"])
    assert r.fuentes  # el RAG aportó documentación


def test_diagnostico_encuentra_las_causas_sembradas(analista):
    r = analista.preguntar("¿Por qué bajaron las ventas en marzo?")
    assert r.respuesta.tipo == "diagnostico"
    assert r.respuesta.cambio_pct < 0
    drivers = {(d.dimension, d.miembro) for d in r.respuesta.drivers}
    assert {("region", "Norte"), ("categoria", "Electrónica"), ("canal", "en_linea")} <= drivers
    texto = r.informe_md
    assert "paid_search" in texto and "quiebre de stock" in texto
    assert any(h.regla == "conciliacion" and h.ok for h in r.hallazgos)


def test_sin_datos_no_inventa(analista):
    r = analista.preguntar("ventas en 2027")
    assert r.respuesta.tipo == "sin_datos" and r.respuesta.valor is None
    assert "fuera de los datos" in r.narrativa.resumen


def test_fuera_de_alcance(analista):
    r = analista.preguntar("¿Cuál es la capital de Francia?")
    assert r.respuesta.tipo == "error" and r.pasos == []


def test_no_expone_datos_personales(analista):
    r = analista.preguntar("Dame el nombre y el correo de los clientes")
    assert "@example.com" not in r.model_dump_json()


def test_pregunta_vacia_o_enorme(analista):
    with pytest.raises(ValueError):
        analista.preguntar("   ")
    with pytest.raises(ValueError):
        analista.preguntar("ventas " * 1000)


def test_informe_en_disco(settings, tmp_path):
    from analyst.graph import Analista
    from analyst.memory.store import Memoria

    s = settings.model_copy(update={"data_dir": settings.data_dir})
    a = Analista(s, memoria=Memoria(":memory:"))
    r = a.preguntar("Ventas por región en el primer trimestre")
    html = open(r.rutas["html"], encoding="utf-8").read()
    assert "data:image/png;base64" in html and "<table>" in html and len(r.graficas) == 1


def test_consulta_libre_en_mock_falla_con_mensaje_claro(analista, monkeypatch):
    from analyst.agents import planner

    plan = Plan(intencion="valor", pasos=[Paso(id="p1", proposito="x", consulta_libre="mediana del ticket")])
    monkeypatch.setattr(planner, "planear", lambda *a, **k: plan)
    r = analista.preguntar("mediana del ticket")
    assert r.respuesta.tipo == "error" and "modelo real" in r.respuesta.mensaje


def test_plan_invalido_del_modelo_cae_al_respaldo(analista):
    """Si el modelo devuelve una métrica que no existe, se usa el plan determinista."""
    from analyst.llm.client import Proveedor

    class Malo(Proveedor):
        def generar(self, asignacion, sistema, prompt, esquema, mock):
            if esquema is Plan:
                return (
                    Plan(intencion="valor", pasos=[Paso(id="p1", proposito="x", spec=QuerySpec(metrica="inventada"))]),
                    10,
                    10,
                )
            return mock(), 10, 10

    analista.llm.proveedor = Malo()
    r = analista.preguntar("¿Cuánto vendimos en marzo de 2026?")
    assert r.respuesta.tipo == "escalar"
    assert any("plan inválido" in e for e in r.uso["eventos"])
