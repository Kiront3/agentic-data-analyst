import pytest

from analyst.llm.client import LLM, Contador, Enrutador, ProveedorMock
from analyst.memory.store import Memoria
from analyst.models import Narrativa
from analyst.rag.retriever import Retriever, partir


def test_preferencia_cambia_respuestas_y_persiste(analista):
    antes = analista.preguntar("¿Cuánto vendimos en marzo de 2026?", usuario="ana")
    conf = analista.preguntar("Recuerda que cuando diga vendimos me refiero a margen bruto", usuario="ana")
    assert conf.respuesta.tipo == "preferencia"
    despues = analista.preguntar("¿Cuánto vendimos en marzo de 2026?", usuario="ana")
    assert despues.pasos[0].spec.metrica == "margen_bruto"
    assert despues.respuesta.valor < antes.respuesta.valor
    otro = analista.preguntar("¿Cuánto vendimos en marzo de 2026?", usuario="luis")
    assert otro.pasos[0].spec.metrica == "ventas_netas"  # la memoria es por usuario


def test_unidades_en_miles(analista):
    analista.preguntar("De ahora en adelante muéstrame los montos en miles", usuario="eva")
    r = analista.preguntar("¿Cuánto vendimos en marzo de 2026?", usuario="eva")
    assert " mil." in r.narrativa.resumen and "millones" not in r.narrativa.resumen


def test_pregunta_repetida_usa_memoria_y_cuesta_menos(analista):
    a = analista.preguntar("Ventas por región en abril de 2026", usuario="rep")
    b = analista.preguntar("ventas por región en abril de 2026", usuario="rep")
    assert not a.desde_memoria and b.desde_memoria
    assert "planificador" not in b.uso["por_agente"]
    assert b.uso["costo_usd"] < a.uso["costo_usd"]
    assert b.respuesta.filas == a.respuesta.filas


def test_respuestas_fallidas_no_se_recuerdan(analista):
    analista.preguntar("ventas en 2027", usuario="x")
    assert analista.memoria.episodios_similares("x", "ventas en 2027") == []


def test_memoria_en_disco_y_olvido(tmp_path):
    ruta = tmp_path / "m.sqlite"
    m = Memoria(ruta)
    m.guardar_preferencia("u", {"tipo": "unidades", "termino": "montos", "valor": "miles"}, "en miles")
    m.guardar_episodio("u", "Ventas de marzo", {"intencion": "valor"}, "f1")
    m.close()
    m = Memoria(ruta)
    assert m.preferencias("u")[0].datos["valor"] == "miles"
    assert m.episodio_exacto("u", "ventas de MARZO", "f1") is not None
    assert m.episodio_exacto("u", "ventas de marzo", "otra-firma") is None
    assert m.olvidar("u") == 2 and m.preferencias("u") == []


def test_rag_recupera_la_definicion_correcta(settings):
    r = Retriever(settings.docs_dir)
    assert r.buscar("¿cómo se calcula el ticket promedio?")[0].seccion == "Ticket promedio"
    assert r.buscar("quiebres de stock")[0].fuente in ("metricas.md", "reglas_negocio.md", "diccionario.md")
    assert any("paid_search" in f.texto for f in r.buscar("recorte en publicidad paid_search en línea"))
    assert [f.seccion for f in partir("# A\nuno\n## B\ndos", "x.md")] == ["A", "B"]


def _llm(settings, perfil="estandar"):
    return LLM(Enrutador(settings.models_file, perfil), ProveedorMock())


def _llamar(llm, contador, agente="planificador"):
    return llm.estructurado(
        agente, "s" * 4000, "p" * 4000, Narrativa, lambda: Narrativa(titulo="t", resumen="r"), contador
    )


def test_costo_y_perfiles(settings):
    caro, barato = Contador(1.0), Contador(1.0)
    _llamar(_llm(settings, "maximo"), caro, "reportero")
    _llamar(_llm(settings, "economico"), barato, "reportero")
    assert caro.llamadas[0].modelo == "claude-opus-5-5" and barato.llamadas[0].modelo == "claude-haiku-5-5"
    assert caro.costo_usd > barato.costo_usd * 10
    assert Enrutador(settings.models_file).costo("claude-opus-5-5", 1_000_000, 1_000_000) == pytest.approx(24.0)
    with pytest.raises(ValueError):
        Enrutador(settings.models_file, "no_existe")


def test_presupuesto_degrada_el_modelo(settings):
    llm = _llm(settings)
    c = Contador(presupuesto_usd=0.015)  # opus proyecta ~0.020, sonnet ~0.010
    _llamar(llm, c)
    assert c.llamadas[0].modelo == "claude-sonnet-5-5" and c.llamadas[0].degradado_desde == "claude-opus-5-5"
    assert "presupuesto justo" in c.eventos[0]


def test_presupuesto_agotado_usa_respaldo_sin_costo(settings):
    c = Contador(presupuesto_usd=0.0000001)
    salida = _llamar(_llm(settings), c)
    assert salida.titulo == "t" and c.llamadas == [] and "respaldo determinista" in c.eventos[0]


def test_pregunta_con_presupuesto_minimo_sigue_respondiendo(analista):
    r = analista.preguntar("¿Cuánto vendimos en marzo de 2026?", presupuesto_usd=1e-9)
    assert r.respuesta.tipo == "escalar" and r.uso["costo_usd"] == 0 and len(r.uso["eventos"]) == 3
