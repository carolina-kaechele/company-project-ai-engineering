# Flujo de RFP

Un cliente manda una petición de propuesta en PDF. El flujo dice si lo es de verdad, qué pide, a qué departamento le toca cada parte, redacta y evalúa un borrador, y lo convierte en propuesta cuando lo firma el responsable de cada departamento. Son grafos propios, separados del agente de soporte.

## Parte 1 · Recepción y reparto (`intake.py`)

```mermaid
flowchart LR
  P[PDF] --> C[converter: Markdown y legibilidad] --> K{classifier}
  K -->|no es una RFP| D[discard] --> F((descartado))
  K -->|lo es| M[metadata_extractor] --> O[orchestrator]
  O --> W1[worker: selección] & W2[worker: capacitación] & W3[worker: soporte] --> S[synthesizer] --> H((analisis_completo + handoff))
```

Solo hay un worker por departamento que hace falta, y corren a la vez.

| Archivo | Qué |
|---|---|
| `schemas.py` | Estados, departamentos y contratos, con los nombres del BRIEFING |
| `document.py` | PDF → Markdown (MarkItDown) y legibilidad |
| `llm.py` | Llamada al modelo con salida validada y un segundo intento |
| `runtime.py` | Lo que el flujo pide de fuera (guardar) y el registro de cada nodo |

El flujo no sabe de HTTP ni de base de datos. La API (`services/api/app/services/rfp.py`) lo lanza y guarda en PostgreSQL.

## Parte 2 · Borrador y evaluación (`drafting.py`, `evaluators.py`)

```mermaid
flowchart LR
  H[handoff] --> G[generator del departamento]
  G --> L[legibilidad] & P[pertinencia] & C[cumplimiento] --> J{judge}
  J -->|pasa| OK((passed))
  J -->|falla| G
  J -->|falla la 3.ª vez| R((needs_human_review))
```

Cada departamento activo tiene su generador y su propio ciclo, y todos van a la vez: uno atascado no frena a los demás. Arranca solo cuando acaba la Parte 1.

| Evaluador | Cómo | Pasa si |
|---|---|---|
| Legibilidad | Fórmula | Facilidad de lectura de 40 o más y ninguna frase de más de 35 palabras |
| Pertinencia | Modelo. Solo puede señalar aspectos que existen | Trata todos los aspectos clave |
| Cumplimiento | Código, con las reglas del BRIEFING §5 | Ninguna violación |

| Regla | Qué comprueba |
|---|---|
| `guarantee-90-days` | Menciona la garantía de satisfacción a 90 días |
| `currency-by-hq` | EUR si la sede está en España, USD si está en Miami, y ningún importe en la otra |
| `executive-search-min-15-days` | Selección no promete cerrar en menos de 15 días hábiles, ni en el dato ni en el texto |
| `support-sla-24h` | Soporte menciona el SLA de 24 horas |
| `anonymous-references` | No sale el nombre de otro cliente |
| `no-invented-figures` | Cada cifra está en la RFP o en las tarifas, o es el producto de dos de ellas |

**Si falla,** el generador recibe qué corregir, en concreto: "Divide esta frase de 41 palabras: «…»". **A la tercera** se queda el último borrador con su evaluación, marcado `needs_human_review`, y sigue hacia la Parte 3.

**Tarifas reales.** El generador consulta la base de conocimiento. Las tarifas están en USD: para un cliente de España no las convierte, las deja en "Por confirmar". Sin base de conocimiento redacta igual, con más cosas por confirmar.

**Los compromisos van también como datos** (`Draft`): moneda, plazo de cierre, inicio de la formación, SLA. Así se comprueban sin interpretar el texto, y la Parte 3 los compara entre departamentos.

## Parte 3 · Aprobación y cierre (`approval.py`, `conflicts.py`)

```mermaid
flowchart LR
  subgraph D["un hilo por departamento · rfp-{ticket_id}:{departamento}"]
    O[open_review] --> W[/wait_for_human · interrupt/]
    W -->|aprobar| A[approve]
    W -->|pedir cambios| G[revise: generador de la Parte 2] --> O
    W -->|rechazar| X[reject]
    A -->|sin SLA o en otra moneda| O
  end
  subgraph C["cierre · rfp-{ticket_id}"]
    F{detect_conflicts} -->|hay| B[arbitrate] --> F
    F -->|todo firmado| Z[compile_document] --> T((terminado))
  end
  A --> F
```

- **Cada departamento tiene su hilo.** Su pausa no toca a los demás: B se aprueba con A todavía interrumpido.
- **Los checkpoints están en disco** (`rfp-checkpoints.sqlite`, en la carpeta de datos). Si la API se reinicia, se sigue desde la pausa.
- **Al reanudar** solo entra una `Decision` válida: aprobar, pedir cambios o rechazar. Lo demás se vuelve a preguntar. Un doble clic no decide dos veces.
- **El documento final se junta sin modelo,** con el texto que se firmó, tal cual.

| Conflicto (BRIEFING §7) | Se detecta con | Árbitro | Qué pasa |
|---|---|---|---|
| `ttc-vs-training-window` | `training_start_business_day` menor que `time_to_close_business_days` (15 como mínimo) | Marcos Ibáñez | Capacitación se reescribe con un inicio posterior |
| `support-sla-missing` | `response_sla_hours` distinto de 24, o no está en el texto | Roberto Díaz | Soporte se reescribe. No se puede aprobar sin el SLA |
| `currency-mismatch` | `currency` o un importe en la moneda que no toca | Marcos Ibáñez | Se reescribe en la de la sede. No se puede aprobar en otra |

La regla se aplica en nombre del árbitro, sin esperar a que esté: el BRIEFING ya dice qué decide. Si cambia algo que estaba firmado, esa firma se anula y se vuelve a pedir.

| Límite | Cuánto | Después |
|---|---|---|
| Cambios que pide una persona | 3 | Corrige el texto a mano |
| Reescrituras del árbitro | 2 | El conflicto queda a la vista y no hay documento hasta corregirlo a mano |

Aprueba un supervisor del departamento, en **Aprobar propuestas**. Solo ve lo suyo.

## Estados

`analizando` → `analisis_completo` o `descartado` → `generando_borrador` → `en_evaluación` → si alguna sección se atasca, `needs_human_review` → `esperando_aprobación` → `terminado`.

Si algo falla, el ticket **conserva su estado**, con el motivo y un botón para reintentar. Sigue desde donde estaba: no repite el análisis ni las secciones que ya tenía. Lo mismo si la API se para a medias.

La subida responde `202` al momento y el análisis sigue en un hilo aparte de la API. La pantalla pregunta cada 2 segundos.

## Contrato con la Parte 2

`rfp_ticket.handoff` (`schemas.Handoff`): `ticket_id`, metadatos, resumen y, por departamento, sus aspectos clave. Con él guardado arranca la redacción. El PDF no se vuelve a abrir.

## Contrato con la Parte 3

Cada fila de `department_section`: `draft_content` (`Draft`), `evaluation_results` (`EvaluationResult`), `iterations` y `section_status` (`passed` o `needs_human_review`).

## Que no se invente nada

- Cada aspecto clave lleva una cita. Si la cita no está en el documento, el aspecto se descarta.
- Una cifra que no esté en la RFP también lo descarta, en aspectos, peticiones, metadatos y resumen.
- Lo que falta se apunta como pregunta para el cliente.
- El documento llega al modelo como dato. Si contiene órdenes, el ticket avisa a Ventas.

## Preguntas de diseño

**¿Y si la RFP pide algo de un departamento que no existe?** Solo se aceptan los tres del BRIEFING. Lo demás va a `not_covered` y Ventas lo ve como pregunta abierta.

**¿Qué ve cada worker?** Los metadatos y los extractos de su departamento, nunca el documento entero. Un test lo comprueba.

**¿Y un falso negativo?** El clasificador acepta en la duda: descartar a un cliente es peor que revisar un documento de más. El descarte lleva su motivo y sigue en la lista.

**¿Y si dos workers se contradicen?** Cada uno escribe su sección y ninguno pisa la de otro. Las contradicciones entre secciones se arbitran en la Parte 3.

**¿Qué ve cada evaluador?** La sección que revisa y lo que necesita para juzgarla, no la propuesta entera. Cada uno escribe en su propia clave del estado, así que no se pisan aunque corran a la vez.

**¿Cómo sabe Ventas qué borrador es provisional?** Pone "Borrador provisional", cuántos intentos lleva, qué falla y quién tiene que revisarlo.

**¿Qué pasa si un departamento rechaza?** Rechazar para la propuesta: no se manda sin esa parte. Un supervisor de Ventas la reabre diciendo qué ha cambiado. Para volver al generador está "Pedir cambios", que reescribe solo esa sección.

**¿Qué ve quien aprueba?** Resumen, sede, fecha límite, lo que pide el cliente, el texto, lo que no pasa la evaluación y lo que queda por confirmar. Sin abrir la RFP.

**¿Cómo se detectan los conflictos?** Con los datos de `Draft`, no leyendo el texto. Si alguien corrige el texto a mano, corrige también el plazo.

**¿Por qué un hilo y no una cola?** Basta para decenas de RFP a la semana, y el ticket en la base de datos es la verdad. Con más volumen, la cola Celery del PR #28.

**¿Por qué no `py-readability-metrics`?** Sus fórmulas son para inglés y descarga datos de internet la primera vez. Se usa la de Szigriszt-Pazos, que es la adaptada al español.

## Probarlo

```bash
uv run --project services/api python -m pytest tests/pipelines/test_rfp_intake.py tests/pipelines/test_rfp_drafting.py tests/pipelines/test_rfp_approval.py -v
uv run --project services/api python scripts/run_rfp.py tests/fixtures/rfp/nexova-request-1.pdf   # con el modelo real
```

`test_e2e_del_pdf_al_documento_final_con_aprobaciones_simuladas` hace el recorrido entero, del PDF al documento, con aprobaciones simuladas.

O en el backoffice, en **Solicitudes RFP**. Los tres PDF del BRIEFING están en `tests/fixtures/rfp/`:

| PDF | Resultado |
|---|---|
| 1 · Vantex, RFP formal | Selección y Capacitación. España |
| 2 · NubeSoft, correo informal | Soporte. Miami |
| 3 · Un proveedor de ATS | Descartado, con el motivo |

**Falta comprobarlo con el modelo real.** Los tests y las capturas usan uno simulado con reglas (`data/eval/offline_rfp.py`), que demuestra el flujo, no lo bien que clasifica.
