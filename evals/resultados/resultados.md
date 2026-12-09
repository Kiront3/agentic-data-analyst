# Resultados de la evaluación

Modo de modelos: `mock`. Preguntas: 31.

> En modo `mock` los agentes son deterministas y los tokens se estiman por longitud del texto. La exactitud mide el sistema (capa semántica, guardas, validador, cálculo de drivers), no la comprensión de un modelo real, y los costos son una proyección con los precios de `config/models.yaml`. Para medir un modelo real hay que correr con `ADA_LLM_MODE=anthropic`.

| Perfil | Exactitud | Costo por pregunta (USD) | Costo total (USD) | Latencia p50 (ms) | Latencia p95 (ms) |
| --- | --- | --- | --- | --- | --- |
| economico | 100.0 % | 0.00370 | 0.1146 | 16 | 186 |
| estandar | 100.0 % | 0.00864 | 0.2680 | 18 | 176 |
| maximo | 100.0 % | 0.01053 | 0.3264 | 15 | 150 |

## Perfil economico

| Categoría | Preguntas | Exactitud |
| --- | --- | --- |
| valor | 8 | 100 % |
| filtro | 4 | 100 % |
| desglose | 7 | 100 % |
| tendencia | 2 | 100 % |
| comparacion | 4 | 100 % |
| diagnostico | 2 | 100 % |
| limites | 4 | 100 % |

| Agente | Modelo | Llamadas | Costo (USD) | Latencia total (ms) |
| --- | --- | --- | --- | --- |
| planificador | claude-sonnet-5-5 | 31 | 0.11163 | 22 |
| validador | claude-haiku-5-5 | 28 | 0.00076 | 0 |
| reportero | claude-haiku-5-5 | 28 | 0.00220 | 0 |

Memoria: de 10 preguntas repetidas, 10 reutilizaron el plan guardado. Costo 0.03238 USD la primera vez contra 0.00070 USD al repetirlas.

## Perfil estandar

| Categoría | Preguntas | Exactitud |
| --- | --- | --- |
| valor | 8 | 100 % |
| filtro | 4 | 100 % |
| desglose | 7 | 100 % |
| tendencia | 2 | 100 % |
| comparacion | 4 | 100 % |
| diagnostico | 2 | 100 % |
| limites | 4 | 100 % |

| Agente | Modelo | Llamadas | Costo (USD) | Latencia total (ms) |
| --- | --- | --- | --- | --- |
| planificador | claude-opus-5-5 | 31 | 0.22326 | 18 |
| validador | claude-haiku-5-5 | 28 | 0.00076 | 0 |
| reportero | claude-sonnet-5-5 | 28 | 0.04399 | 0 |

Memoria: de 10 preguntas repetidas, 10 reutilizaron el plan guardado. Costo 0.07303 USD la primera vez contra 0.00967 USD al repetirlas.

## Perfil maximo

| Categoría | Preguntas | Exactitud |
| --- | --- | --- |
| valor | 8 | 100 % |
| filtro | 4 | 100 % |
| desglose | 7 | 100 % |
| tendencia | 2 | 100 % |
| comparacion | 4 | 100 % |
| diagnostico | 2 | 100 % |
| limites | 4 | 100 % |

| Agente | Modelo | Llamadas | Costo (USD) | Latencia total (ms) |
| --- | --- | --- | --- | --- |
| planificador | claude-opus-5-5 | 31 | 0.22326 | 17 |
| validador | claude-sonnet-5-5 | 28 | 0.01514 | 0 |
| reportero | claude-opus-5-5 | 28 | 0.08798 | 0 |

Memoria: de 10 preguntas repetidas, 10 reutilizaron el plan guardado. Costo 0.08686 USD la primera vez contra 0.02350 USD al repetirlas.
