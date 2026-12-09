import pytest

from analyst.warehouse.db import SQLError, SQLRechazado, Warehouse, check_sql

RECHAZADAS = [
    "DROP TABLE pedidos",
    "DELETE FROM pedidos",
    "UPDATE pedidos SET estatus = 'x'",
    "INSERT INTO pedidos VALUES (1)",
    "CREATE TABLE x AS SELECT 1",
    "SELECT 1; SELECT 2",
    "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM '/etc/passwd'",
    "SELECT * FROM information_schema.tables",
    "SELECT * FROM otra_tabla",
    "COPY pedidos TO 'x.csv'",
    "ATTACH 'x.db'",
    "PRAGMA database_list",
    "SET enable_external_access = true",
    "SELECT getenv('HOME')",
    "SELECT * FROM clientes",
    "SELECT nombre FROM clientes",
    "SELECT c.email FROM clientes c JOIN pedidos p USING (cliente_id)",
    "WITH x AS (SELECT email FROM clientes) SELECT * FROM x",
    "SELECT p.* , c.* FROM pedidos p JOIN clientes c USING (cliente_id)",
    "esto no es sql",
]


@pytest.mark.parametrize("sql", RECHAZADAS)
def test_rechaza(sql):
    with pytest.raises(SQLRechazado):
        check_sql(sql)


def test_permite_lectura_y_pone_limite():
    assert check_sql("SELECT region, COUNT(*) FROM pedidos GROUP BY 1").endswith("LIMIT 500")
    assert "LIMIT 500" in check_sql("SELECT region FROM pedidos LIMIT 100000")
    assert check_sql("SELECT region FROM pedidos LIMIT 5").endswith("LIMIT 5")
    assert check_sql("SELECT COUNT(*) FROM clientes")
    assert check_sql("WITH x AS (SELECT region FROM pedidos) SELECT * FROM x")


def test_nombre_de_producto_no_es_pii():
    sql = "SELECT pr.nombre FROM productos pr JOIN pedido_lineas l USING (producto_id) JOIN pedidos p USING (pedido_id) JOIN clientes c USING (cliente_id)"
    assert check_sql(sql)
    with pytest.raises(SQLRechazado):  # sin calificador no se sabe de qué tabla viene
        check_sql(
            "SELECT nombre FROM productos JOIN pedido_lineas USING (producto_id) JOIN pedidos USING (pedido_id) JOIN clientes USING (cliente_id)"
        )


def test_warehouse_es_solo_lectura_y_sin_archivos(settings):
    wh = Warehouse(settings.warehouse_path)
    assert wh.run("SELECT COUNT(*) AS n FROM pedidos").filas[0][0] > 0
    assert "email" not in wh.schema_text() and "nombre VARCHAR" in wh.schema_text()  # productos.nombre sí
    with pytest.raises(SQLError):
        wh.run("SELECT no_existe FROM pedidos")


def test_timeout(settings):
    wh = Warehouse(settings.warehouse_path, timeout_s=0.05)
    with pytest.raises(SQLError, match="límite"):
        wh.run("SELECT COUNT(*) FROM pedido_lineas a, pedido_lineas b, pedidos c")
