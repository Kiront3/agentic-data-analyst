# Arquitectura

## Flujo

El grafo está en `analyst/graph.py` (LangGraph). El estado viaja entre nodos como un diccionario tipado.

1. **recordar**. Carga las preferencias del usuario, busca preguntas anteriores parecidas y recupera los fragmentos de documentación relevantes.
2. **planificar**. Si la misma pregunta ya se respondió y validó con las mismas preferencias, reutiliza el plan guardado. Si no, llama al planificador.
3. **consultar**. El agente de SQL ejecuta cada paso del plan.
4. **validar**. Si el validador rechaza el plan por pertinencia o por un error de ejecución, vuelve a planificar una vez con el motivo del rechazo.
5. **informar**. Construye la respuesta estructurada, la redacción, las gráficas y el informe.
6. **memorizar**. Guarda el plan solo si la respuesta pasó la validación.

Una frase como "recuerda que..." toma un camino corto: se guarda la preferencia y se confirma.

## Por qué una capa semántica

Dejar que un modelo escriba SQL libre para "ventas netas" produce, tarde o temprano, una versión que olvida excluir las cancelaciones. Aquí la definición vive en `analyst/semantic/metrics.yaml` y el planificador solo elige: métrica, dimensiones, filtros, periodo y periodo de comparación (`QuerySpec`). El compilador (`analyst/semantic/layer.py`) genera siempre el mismo SQL para la misma especificación.

El SQL libre sigue existiendo como salida de emergencia: un paso puede llevar `consulta_libre`, una descripción en español de lo que hay que calcular. Ese SQL lo escribe el agente de SQL viendo el esquema y la documentación, pasa por las mismas guardas y tiene hasta dos reintentos con el error como retroalimentación.

## Diagnósticos

Una pregunta de "por qué" genera un plan fijo: el total comparado contra el periodo anterior, el mismo cambio desglosado por cada dimensión, el cruce de región y categoría, el gasto de marketing por canal y los quiebres de stock. El reportero calcula, para cada miembro de cada dimensión, qué fracción del cambio total explica. Esas fracciones no suman 100 % entre dimensiones porque son cortes distintos del mismo cambio.

## Memoria

`analyst/memory/store.py`, SQLite, separada por usuario.

- **Preferencias**. Alias de métricas y unidades de presentación. Se aplican al planificar y al dar formato.
- **Episodios**. Pregunta, plan y una firma de las preferencias vigentes y de la fecha de corte de los datos. La reutilización exige la misma pregunta normalizada y la misma firma, de modo que cambiar una preferencia o cargar datos nuevos invalida lo guardado. Los episodios parecidos, sin ser idénticos, se pasan al planificador como ejemplos.

Se guardan como máximo 500 episodios por usuario. `analyst forget --usuario X` o `DELETE /memory/X` borran todo lo de un usuario.

## RAG

`analyst/rag/retriever.py` parte cada Markdown de `docs/datos/` por encabezado y recupera con BM25. Para documentación de datos, donde importan los nombres exactos de columnas y métricas, la búsqueda léxica funciona bien y no añade costo ni dependencias. Si el corpus crece a cientos de páginas, la clase `Retriever` es el punto donde cambiar a embeddings.

## Modo mock

Cada agente entrega, junto con su prompt, una función determinista que produce la misma salida estructurada. En modo `mock` responde esa función; en modo `anthropic` responde Claude y la función queda como respaldo si el modelo falla, se sale del catálogo o se acaba el presupuesto. Por eso el sistema completo se puede probar y evaluar sin API keys, y por eso un fallo del proveedor degrada la respuesta en lugar de tumbarla.

El planificador determinista (`analyst/agents/nlu.py`) entiende las formas habituales de preguntar por una métrica, un periodo, un desglose, una comparación o una causa. No entiende lenguaje arbitrario.
