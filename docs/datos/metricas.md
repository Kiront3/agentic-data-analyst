# Definiciones de métricas

Estas definiciones son las oficiales del área de finanzas. Si un tablero muestra otra cifra, la que vale es la de aquí.

## Ventas netas

Suma de `cantidad * precio_unitario * (1 - descuento)` de los pedidos con estatus completada. No incluye pedidos cancelados ni devueltos, ni IVA. También se le llama ingresos o facturación. Se atribuye a la fecha del pedido.

## Margen bruto

Ventas netas menos el costo de lo vendido: suma de `cantidad * (precio_unitario * (1 - descuento) - costo_unitario)` de pedidos completados. También se le llama utilidad bruta.

## Pedidos

Número de pedidos distintos con estatus completada. También se les llama órdenes.

## Unidades vendidas

Suma de `cantidad` de pedidos completados. Cuando alguien pregunta por los productos "más vendidos" se refiere a unidades, no a importe.

## Ticket promedio

Ventas netas entre número de pedidos completados. No se puede sumar entre regiones ni entre meses: hay que recalcularlo.

## Clientes activos

Clientes distintos con al menos un pedido completado en el periodo. No se puede sumar entre periodos porque un cliente puede comprar en varios.

## Tasa de cancelación

Pedidos cancelados entre pedidos totales (de cualquier estatus) en el periodo.

## Gasto en marketing

Suma de `monto` de la tabla gasto_marketing. No está asignado a regiones ni a categorías.

## Días-producto en quiebre de stock

Número de renglones de quiebres_stock: cada uno es un producto que pasó un día sin inventario en una región. Sirve para explicar ventas perdidas.
