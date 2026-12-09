# Diccionario de datos

Warehouse de una cadena minorista mexicana con tiendas físicas, venta en línea y mayoreo. Cubre del 1 de enero de 2025 al 30 de junio de 2026. Todos los montos están en pesos mexicanos (MXN) sin IVA.

## Tabla pedidos

Un renglón por pedido. Columnas: `pedido_id`, `fecha` (fecha en que se levantó el pedido), `cliente_id`, `canal` (tienda, en_linea o mayoreo), `region` (región donde se entrega o se compra: Norte, Centro, Occidente, Bajío o Sur) y `estatus` (completada, cancelada o devuelta).

## Tabla pedido_lineas

Un renglón por producto dentro de un pedido. Columnas: `pedido_id`, `producto_id`, `cantidad` (unidades), `precio_unitario` (precio de lista al momento de la venta) y `descuento` (fracción entre 0 y 1 que se resta al precio). El importe de una línea es `cantidad * precio_unitario * (1 - descuento)`.

## Tabla productos

Catálogo de 60 productos. Columnas: `producto_id`, `nombre`, `categoria` (Electrónica, Hogar, Ropa, Deportes, Juguetes o Belleza), `costo_unitario` y `precio_lista`.

## Tabla clientes

Un renglón por cliente. Columnas: `cliente_id`, `segmento` (consumidor, pyme o corporativo), `region` (región de residencia del cliente) y `fecha_alta`. Las columnas `nombre` y `email` son datos personales: el analista no puede consultarlas.

## Tabla gasto_marketing

Gasto diario en publicidad. Columnas: `fecha`, `canal_marketing` (paid_search, social, email o tv) y `monto`. El canal paid_search es el que más tráfico lleva a la venta en línea.

## Tabla quiebres_stock

Un renglón por producto, región y día en que el producto estuvo sin inventario. Columnas: `producto_id`, `region` y `fecha`. Si un producto no aparece un día, tuvo inventario.
