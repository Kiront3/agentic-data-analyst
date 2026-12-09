# Control de costo y latencia

Todo se configura en `config/models.yaml`.

## Modelo por agente

No todos los agentes necesitan el mismo modelo. El planificador decide qué se calcula, así que un error suyo arruina la respuesta entera; el validador responde una pregunta de sí o no; el reportero redacta sobre cifras ya calculadas.

| Perfil | Planificador | SQL | Validador | Reportero |
| --- | --- | --- | --- | --- |
| economico | Sonnet 5.5, esfuerzo bajo | Sonnet 5.5 | Haiku 5.5 | Haiku 5.5 |
| estandar (por defecto) | Opus 5.5, esfuerzo medio | Opus 5.5 | Haiku 5.5 | Sonnet 5.5 |
| maximo | Opus 5.5, esfuerzo alto | Opus 5.5 | Sonnet 5.5 | Opus 5.5 |

El perfil se elige con `ADA_PROFILE`, con `--perfil` en la línea de comandos o con el campo `perfil` de la API. Cuál conviene es una pregunta empírica: `python -m evals.run --perfiles ...` pone exactitud, costo y latencia de cada uno en la misma tabla.

## Presupuesto por pregunta

Cada pregunta tiene un presupuesto en dólares (0.10 por defecto). Antes de cada llamada se proyecta su costo:

1. Si cabe, se usa el modelo asignado.
2. Si no cabe, se baja por la cadena de degradación (Opus a Sonnet a Haiku) hasta que quepa.
3. Si ningún modelo cabe, responde el respaldo determinista del agente, sin costo.

La pregunta siempre se responde y lo ocurrido queda en `uso.eventos`.

## Otras palancas

- **Memoria**. Una pregunta repetida reutiliza su plan y se salta la llamada más cara. En la evaluación, repetir diez preguntas cuesta entre 73 y 98 % menos, según el perfil.
- **Capa semántica**. Las métricas conocidas se compilan: el agente de SQL no gasta tokens en ellas.
- **Caché de prompts**. El prompt de sistema de cada agente (catálogo, esquema, reglas) va marcado como cacheable.
- **Esfuerzo por agente**. Bajo para validar y redactar, medio o alto para planear.

## Latencia

Cada agente tiene un objetivo de latencia por llamada. Superarlo no falla la pregunta; se registra como evento para detectar regresiones. La respuesta de la API incluye la latencia de punta a punta y la de cada agente.

## Qué se reporta

Cada respuesta trae en `uso` el costo total, el presupuesto, y por agente el modelo, las llamadas, los tokens de entrada y salida, el costo y la latencia. El costo se calcula con los precios de `config/models.yaml`, a precio completo de entrada, sin descontar las lecturas de caché, así que es una cota superior. Los precios cambian: revisa la lista vigente antes de confiar en los totales.
