from pathlib import Path

import pytest

from analyst.config import Settings
from analyst.graph import Analista
from analyst.memory.store import Memoria
from analyst.warehouse.generate import build


@pytest.fixture(scope="session")
def settings(tmp_path_factory) -> Settings:
    data = tmp_path_factory.mktemp("data")
    s = Settings(llm_mode="mock", data_dir=Path(data), _env_file=None)
    build(s.warehouse_path, pedidos_por_dia=40)  # warehouse más chico: mismas reglas, pruebas rápidas
    return s


@pytest.fixture
def analista(settings) -> Analista:
    return Analista(settings, memoria=Memoria(":memory:"), guardar_informes=False)
