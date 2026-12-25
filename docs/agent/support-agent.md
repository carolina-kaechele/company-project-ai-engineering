# Agente de soporte (LangGraph)

El RAG del Hito 7 como grafo: mismas funciones (`retrieve()` y `generate_answer()` de `data/pipelines/rag.py`), con el flujo a la vista.

```mermaid
flowchart LR
  S((inicio)) --> RQ[receive_question]
  RQ -->|vacía| RE[reject_empty] --> F((fin))
  RQ -->|inyección| RI[refuse_injection] --> F
  RQ -->|válida| CS[choose_sources]
  CS -->|tickets| QI[query_incidents]
  CS -->|stock| QV[query_inventory]
  CS -->|documentos| R[retrieve]
  QI & QV -->|ok| AT[answer_from_tool]
  QI & QV -->|fallo, timeout o no existe| TF[tool_fallback]
  AT & TF -->|queda otra fuente| R
  AT & TF -->|no queda| F
  R -->|sin contexto| NI[no_information] --> F
  R -->|con contexto| G[generate] --> F
```

| Qué | Dónde |
|---|---|
| Estado | `services/api/app/agent/state.py` |
| Nodos, uno por responsabilidad | `services/api/app/agent/nodes.py` |
| Elección de fuentes | `services/api/app/agent/planner.py` |
| Tools (tickets e inventario) | `services/api/app/agent/tools.py` |
| Aristas, compilación y checkpointer | `services/api/app/agent/graph.py` |
| Ejecución y traces | `services/api/app/agent/runner.py`, `traces.py` |
| Endpoints | `services/api/app/routers/agent.py` |

## Decisiones

- **Sin historial en el estado.** Cada pregunta se responde con lo recuperado; arrastrar la conversación solo gastaría tokens.
- **Compilación al arrancar.** `main.py` llama a `get_graph()`: con un error de estructura, la API no arranca.
- **Checkpoints en SQLite** (`services/api/data/agent-checkpoints.sqlite`), uno por transición. Si falla `generate`, se retoma desde ahí sin repetir la recuperación (`test_un_fallo_queda_en_el_trace_y_se_retoma_desde_el_checkpoint`).
- **Traces propios**, no LangSmith: preguntas y documentos internos no salen de Nexova. Un JSON por corrida en `services/api/data/agent-traces/`, y también en `GET /agent/runs/{run_id}`.
- **Sin contexto no se llama al modelo.** `no_information` responde con un texto fijo.

## Elegir la fuente

- **Ticket concreto en la pregunta** (`ticket 482`, `NXV-000482` o el uuid): reglas, sin gastar una llamada.
- **Cualquier otra pregunta**: elige el modelo. Devuelve un JSON que se valida contra el contrato de cada tool; si no encaja o el modelo falla, deciden las reglas. El trace guarda quién decidió (`decided_by`).
- El modelo no puede aportar un id de ticket: solo vale el que escribió la persona.

## Tools

| Tool | Lee de | Entrada | Salida |
|---|---|---|---|
| `lookup_tickets` | Gestor de incidencias | `ticket_id` o filtros (`status`, `category`, `origin`, `branch`) | estado, categoría, origen, sede y fechas |
| `lookup_inventory` | Inventario | producto, categoría y oficina | nombre, SKU, oficina y stock |

- **En proceso**, por la capa de servicio: gestor, inventario y agente son la misma API. Por eso no hay token de servicio; la autenticación la exige `/agent/query`.
- **Solo lectura**: un test comprueba que las tools solo importan funciones de consulta.
- **Timeout de 4 s** (`TOOL_TIMEOUT_SECONDS`).
- **Fallback**: si la tool falla, tarda o el ticket no existe, `tool_fallback` lo dice. Las respuestas con datos salen de plantillas, no del modelo, así que no puede inventar un estado.
- El título y la descripción de los tickets no llegan al agente: son texto libre de clientes.

## Probarlo

```bash
curl -X POST localhost:8000/agent/query -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"question":"¿Qué tarifa tiene el headhunting ejecutivo?"}'
curl localhost:8000/agent/runs/<run_id> -H "Authorization: Bearer $TOKEN"
```

## Evals

Leen los traces de `tests/pipelines/traces/`; no ejecutan el agente.

```bash
uv run --project services/api python -m pytest tests/pipelines
```

Los traces del repo se grabaron **sin red** (`"backend": "offline"`): documentos y grafo reales, con la recuperación puntuada por palabras y la respuesta copiada del corpus. Comprueban flujo y anclaje, no la redacción del modelo. Para grabarlos con el modelo real, con `GEEKS_LLM_API_KEY` y Qdrant indexado:

```bash
uv run --project services/api python scripts/record_agent_traces.py --live
```
