# Seguridad

## Qué puede salir mal y qué lo impide

| Riesgo | Control | Dónde |
| --- | --- | --- |
| El modelo escribe SQL destructivo o lo inyecta el usuario | Conexión de solo lectura. Solo una sentencia `SELECT`, revisada sobre el árbol sintáctico, no con expresiones regulares. | `warehouse/db.py: check_sql`, `conectar` |
| Lectura de archivos o salida a la red desde SQL | `enable_external_access = false` con la configuración bloqueada. Funciones de tabla y prefijos como `read_`, `glob` o `getenv` rechazados. | `warehouse/db.py` |
| Exposición de datos personales | `clientes.nombre` y `clientes.email` no se pueden seleccionar, ni con `SELECT *`. Tampoco aparecen en el esquema que ve el modelo. | `warehouse/db.py: COLUMNAS_PII` |
| Acceso a tablas del sistema u otras bases | Lista de tablas permitidas. Sin esquemas ni catálogos calificados. | `warehouse/db.py: TABLAS_PERMITIDAS` |
| Consultas que agotan recursos | `LIMIT` obligatorio (500 filas) y tiempo máximo (10 s) con interrupción. | `Warehouse.run` |
| Inyección por valores de filtro | Valores validados contra el catálogo y contra un patrón de caracteres antes de compilar. | `semantic/layer.py: validar` |
| Inyección de instrucciones en la pregunta, la documentación o la memoria | Ese contenido va delimitado y declarado como datos en los prompts. Aunque el modelo obedeciera, solo puede producir un plan del catálogo o un `SELECT` que pasa las guardas. | prompts de `agents/` |
| Cifras inventadas en la redacción | Anclaje: cada número del texto debe corresponder a un valor de los resultados. | `agents/reporter.py: numeros_sin_respaldo` |
| Cifras mal calculadas | Conciliación contra una consulta independiente, cobertura de fechas, nulos y signos. | `agents/validator.py` |
| Gasto descontrolado | Presupuesto por pregunta, degradación de modelo y respaldo determinista. | `llm/client.py` |
| Memoria de un usuario filtrada a otro | Todas las consultas de memoria filtran por usuario. | `memory/store.py` |
| Lectura de archivos por la API de informes | El identificador y el nombre de archivo se validan con patrones estrictos. | `api.py: report` |

El principio es que ninguna defensa depende de que el modelo se porte bien. Los prompts piden buen comportamiento; el código lo garantiza.

## Lo que no cubre

- La API tiene un token compartido opcional, no usuarios ni roles. El campo `usuario` lo declara quien llama. En producción debe venir de un token firmado por el proveedor de identidad, como en `agentic-support-platform`.
- No hay permisos por fila ni por columna más allá de la lista de datos personales. Todos los usuarios ven los mismos agregados.
- No hay límite de peticiones por usuario. El presupuesto es por pregunta, no por día.
- La detección de datos personales es por nombre de columna. Una columna nueva con datos personales hay que añadirla a `COLUMNAS_PII`.
