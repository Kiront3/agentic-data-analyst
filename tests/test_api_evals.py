import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(settings, monkeypatch):
    from analyst import api, config

    s = settings.model_copy(update={"api_token": "secreto"})
    monkeypatch.setattr(config, "get_settings", lambda: s)
    monkeypatch.setattr(api, "get_settings", lambda: s)
    api._analistas.clear()
    with TestClient(api.app) as c:
        yield c
    api._analistas.clear()


AUTH = {"Authorization": "Bearer secreto"}


def test_health_y_auth(client):
    assert client.get("/health").json()["modo"] == "mock"
    assert client.post("/ask", json={"pregunta": "ventas de marzo"}).status_code == 401
    assert client.post("/ask", json={"pregunta": "x"}, headers={"Authorization": "Bearer otro"}).status_code == 401


def test_ask_e_informe(client):
    r = client.post("/ask", json={"pregunta": "Ventas por región en marzo de 2026", "usuario": "api"}, headers=AUTH)
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["respuesta"]["tipo"] == "tabla" and len(cuerpo["respuesta"]["filas"]) == 5
    assert client.get(cuerpo["informe_url"], headers=AUTH).status_code == 200
    assert client.get(cuerpo["informe_url"]).status_code == 401
    assert client.get("/reports/../../etc/passwd", headers=AUTH).status_code == 404
    assert client.get(f"/reports/{cuerpo['id']}/..%2F..%2Fx.md", headers=AUTH).status_code == 404
    assert client.delete("/memory/api", headers=AUTH).json()["borrados"] >= 1


def test_validacion_de_entrada(client):
    assert client.post("/ask", json={"pregunta": ""}, headers=AUTH).status_code == 422
    assert client.post("/ask", json={"pregunta": "x", "usuario": "a b;c"}, headers=AUTH).status_code == 422
    assert client.post("/ask", json={"pregunta": "ventas", "perfil": "nope"}, headers=AUTH).status_code == 400


def test_evaluacion_de_referencia(settings, monkeypatch, tmp_path):
    """Todas las preguntas de referencia deben acertar en modo mock."""
    from evals import run

    monkeypatch.setattr(run, "get_settings", lambda: settings)
    corrida = run.evaluar("estandar")
    fallos = [(c["id"], c["motivo"]) for c in corrida["casos"] if not c["ok"]]
    assert fallos == []
    assert corrida["memoria"]["desde_memoria"] == corrida["memoria"]["preguntas_repetidas"]
    assert "Exactitud" in run.a_markdown([corrida])
