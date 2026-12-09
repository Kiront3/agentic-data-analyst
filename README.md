# agentic-data-analyst

Analista de datos multiagente para negocio. Haces una pregunta en lenguaje natural ("¿por qué bajaron las ventas en marzo?") y cuatro agentes se reparten el trabajo: uno planea, otro escribe y ejecuta SQL sobre el data warehouse, otro valida los números y otro arma un informe con gráficas.

Es el tercer proyecto de una serie sobre sistemas multiagente. Los dos primeros cubren soporte al cliente y seguridad (SOC). Este cubre lo que aquellos dejan fuera: un caso de negocio, memoria a largo plazo, RAG sobre la documentación de los datos, evaluaciones de exactitud contra preguntas de referencia y control de costo y latencia por modelo.

## Arranque en dos minutos

No necesita API keys: en modo `mock` los agentes son deterministas y todo el sistema corre igual.

```bash
python -m venv .venv && source .venv/bin/activate    # en Windows: .venv\Scripts\activate
pip install -e ".[dev]"
analyst seed                                          # genera el warehouse de ejemplo (DuckDB)
analyst ask "¿Por qué bajaron las ventas en marzo?"
```

La respuesta sale en la terminal y el informe completo, con gráficas, queda en `data/reports/<id>/informe.html`.

```text
Ventas netas bajó 10.5 % en marzo de 2026 frente a febrero de 2026: pasó de $17.64 millones a $15.78 millones.

- Categoría Electrónica: -$1.84 millones (-16.7 %), equivale al 99 % de la caída total.
- Canal en_linea: -$1.69 millones (-31.6 %), equivale al 91 % de la caída total.
- Región Norte: -$1.53 millones (-45.8 %), equivale al 82 % de la caída total.
- La combinación que más cambió es Norte / Electrónica: -$1.72 millones (-85.2 %).
- El gasto de marketing en paid_search bajó 56.3 % (de $1.19 millones a $521.9 mil).
- Hubo 250 días-producto en quiebre de stock en Norte / Electrónica (contra 0 en el periodo anterior).
```

Más preguntas para probar:

```bash
analyst ask "Top 5 productos más vendidos en 2025"
analyst ask "Evolución mensual del margen bruto en 2026"
analyst ask "Compara el ticket promedio de mayo vs abril"
analyst ask "Recuerda que quiero los montos en miles"      # memoria: aplica a las siguientes preguntas
analyst ask "¿Cuánto vendimos en 2027?"                     # responde que no hay datos, no inventa
```

Para usar modelos Claude reales: `ADA_LLM_MODE=anthropic` y credenciales en el entorno (`ant auth login` o `ANTHROPIC_API_KEY`).

## Cómo funciona

```mermaid
flowchart LR
    U([Pregunta]) --> R[recordar<br/>memoria + RAG]
    R --> P[Planificador]
    P -->|plan sobre la capa semántica| S[Agente de SQL]
    S -->|resultados| V[Validador]
    V -->|plan rechazado| P
    V --> I[Reportero]
    I --> M[memorizar]
    M --> O([Respuesta + informe])
    P -.->|"recuerda que..."| PR[guardar preferencia]
    S <--> W[(DuckDB<br/>solo lectura)]
    V <--> W
```

| Agente | Qué hace | Qué lo mantiene honesto |
| --- | --- | --- |
| Planificador | Convierte la pregunta en un plan: métrica, desglose, filtros, periodos. Un "por qué" se vuelve un diagnóstico que descompone el cambio por cada dimensión. | Solo puede usar métricas y valores del catálogo. Un plan fuera del catálogo se descarta. |
| Agente de SQL | Compila el plan a SQL con la capa semántica, o escribe SQL libre cuando la capa no alcanza, y lo ejecuta. Si falla, lee el error y reintenta. | Guardas: solo `SELECT`, tablas permitidas, sin datos personales, sin archivos ni red, con `LIMIT` y tiempo máximo. |
| Validador | Concilia cada desglose contra un total calculado en otra consulta, revisa cobertura de fechas, nulos y signos, y juzga si el plan responde la pregunta. | Las comprobaciones numéricas son código, no opinión del modelo. |
| Reportero | Calcula qué explica el cambio, redacta, dibuja las gráficas y arma el informe. | Anclaje: cada cifra del texto debe existir en los resultados; si no, la redacción se descarta. |

Piezas de soporte:

- **Capa semántica** (`analyst/semantic/metrics.yaml`): la definición única de cada métrica. El modelo elige qué calcular; el SQL de las métricas conocidas no se improvisa.
- **RAG** (`docs/datos/`): diccionario de datos, definiciones de métricas, reglas de negocio y glosario. Cada informe cita los fragmentos que usó.
- **Memoria a largo plazo** (SQLite, por usuario): preferencias ("cuando diga ventas me refiero a margen bruto") y preguntas ya validadas. Una pregunta repetida reutiliza su plan sin llamar al modelo.
- **Costo y latencia** (`config/models.yaml`): modelo y esfuerzo por agente, tres perfiles, presupuesto por pregunta con degradación a un modelo más barato y objetivo de latencia por agente.

Detalle en [docs/arquitectura.md](docs/arquitectura.md), [docs/seguridad.md](docs/seguridad.md), [docs/evaluaciones.md](docs/evaluaciones.md) y [docs/costos.md](docs/costos.md).

## Evaluaciones

`evals/golden.yaml` tiene 31 preguntas de referencia. La respuesta esperada de cada una se calcula con SQL escrito a mano que no pasa por ningún agente ni por la capa semántica.

```bash
python -m evals.run --perfiles economico,estandar,maximo --umbral 0.9
```

Última corrida en modo `mock` ([evals/resultados/resultados.md](evals/resultados/resultados.md)):

| Perfil | Exactitud | Costo proyectado por pregunta (USD) |
| --- | --- | --- |
| economico | 100 % | 0.0037 |
| estandar | 100 % | 0.0086 |
| maximo | 100 % | 0.0105 |

Cómo leer estos números: en modo `mock` el planificador es un intérprete de reglas, así que el 100 % dice que la capa semántica, las guardas, el validador y el cálculo de causas son correctos, no que un modelo real entienda cualquier pregunta. Los costos son una proyección con tokens estimados. La comparación real entre modelos sale de correr lo mismo con `ADA_LLM_MODE=anthropic`; todavía no se ha corrido.

## API

```bash
analyst serve          # http://127.0.0.1:8000/docs
curl -s localhost:8000/ask -H 'content-type: application/json' \
  -d '{"pregunta": "Ventas por región en el primer trimestre", "usuario": "ana", "perfil": "economico"}'
```

La respuesta trae la cifra estructurada, el plan, el SQL de cada paso, los hallazgos del validador, el uso por agente (modelo, tokens, costo, latencia) y la URL del informe. Con `ADA_API_TOKEN` definido, la API exige `Authorization: Bearer <token>`.

Con Docker: `docker compose up --build`.

## Desarrollo

```bash
make test     # 77 pruebas, incluida la evaluación completa
make lint     # ruff, formato y bandit
make eval     # exactitud, costo y latencia por perfil
```

El CI (`.github/workflows/ci.yml`) corre lint, bandit, pip-audit, pruebas con cobertura mínima de 85 %, la evaluación con umbral de 90 %, gitleaks, y construye y escanea la imagen con Trivy.

## Estado y límites

- Probado de punta a punta en modo `mock`. El modo `anthropic` está implementado pero no se ha ejecutado contra la API.
- La imagen de Docker y el workflow de CI no se han ejecutado todavía.
- Los datos son sintéticos y llevan sembradas las dos causas de la caída de marzo (quiebre de stock y recorte de marketing). Para un caso real: apuntar `Warehouse` al warehouse del cliente, reescribir `metrics.yaml` con sus métricas y cargar su documentación en `docs/datos/`.
- El informe señala coincidencias temporales, no causalidad demostrada.
