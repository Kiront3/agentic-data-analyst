from datetime import date

import pytest

from analyst.models import Periodo, QuerySpec
from analyst.semantic.layer import SpecInvalida, get_layer
from analyst.warehouse.db import Warehouse

MAR = Periodo(inicio=date(2026, 3, 1), fin=date(2026, 3, 31))
FEB = Periodo(inicio=date(2026, 2, 1), fin=date(2026, 2, 28))


def test_todas_las_metricas_compilan_y_corren(settings):
    capa, wh = get_layer(), Warehouse(settings.warehouse_path)
    for nombre in capa.metricas:
        for dim in [None, *capa.dimensiones_de(nombre)]:
            spec = QuerySpec(metrica=nombre, dimensiones=[dim] if dim else [], periodo=MAR, comparar_con=FEB)
            assert wh.run(capa.compilar(spec)).columnas[-1] == "cambio_pct"


def test_desglose_suma_el_total(settings):
    capa, wh = get_layer(), Warehouse(settings.warehouse_path)
    spec = QuerySpec(metrica="ventas_netas", dimensiones=["region", "canal"], periodo=MAR)
    partes = sum(f[-1] for f in wh.run(capa.compilar(spec)).filas)
    total = wh.run(capa.compilar(capa.total(spec))).filas[0][0]
    assert partes == pytest.approx(total)


@pytest.mark.parametrize(
    "spec",
    [
        QuerySpec(metrica="inventada"),
        QuerySpec(metrica="gasto_marketing", dimensiones=["region"]),
        QuerySpec(metrica="ventas_netas", filtros={"region": "Marte"}),
        QuerySpec(metrica="ventas_netas", filtros={"region": "Norte' OR 1=1 --"}),
        QuerySpec(metrica="ventas_netas", dimensiones=["region"], limite=0),
        QuerySpec(metrica="ventas_netas", periodo=Periodo(inicio=date(2026, 3, 2), fin=date(2026, 3, 1))),
    ],
)
def test_rechaza_specs_invalidas(spec):
    with pytest.raises(SpecInvalida):
        get_layer().compilar(spec)
