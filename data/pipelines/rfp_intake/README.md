# Flujo de RFP

Un cliente manda una petición de propuesta en PDF. El flujo dice si lo es de verdad, qué pide y a qué departamento hay que pedirle cada cosa. Es un grafo propio, `rfp_intake`, separado del agente de soporte.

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

## Estados

`analizando` → `analisis_completo` o `descartado`. Si algo falla, el ticket **se queda en `analizando`** con el motivo y un botón para reintentar. Lo mismo si la API se para a medias.

La subida responde `202` al momento y el análisis sigue en un hilo aparte de la API. La pantalla pregunta cada 2 segundos.

## Contrato con la Parte 2

`rfp_ticket.handoff` (`schemas.Handoff`): `ticket_id`, metadatos, resumen y, por departamento, sus aspectos clave. Que exista, con el ticket en `analisis_completo`, es la señal de que se puede redactar. No hace falta volver a abrir el PDF.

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

**¿Por qué un hilo y no una cola?** Basta para decenas de RFP a la semana, y el ticket en la base de datos es la verdad. Con más volumen, la cola Celery del PR #28.

**¿Por qué no `py-readability-metrics`?** Sus fórmulas son para inglés y descarga datos de internet la primera vez. Se usa la de Szigriszt-Pazos, que es la adaptada al español.

## Probarlo

```bash
uv run --project services/api python -m pytest tests/pipelines/test_rfp_intake.py -v
uv run --project services/api python scripts/run_rfp.py tests/fixtures/rfp/nexova-request-1.pdf   # con el modelo real
```

O en el backoffice, en **Solicitudes RFP**. Los tres PDF del BRIEFING están en `tests/fixtures/rfp/`:

| PDF | Resultado |
|---|---|
| 1 · Vantex, RFP formal | Selección y Capacitación. España |
| 2 · NubeSoft, correo informal | Soporte. Miami |
| 3 · Un proveedor de ATS | Descartado, con el motivo |

**Falta comprobarlo con el modelo real.** Los tests y las capturas usan uno simulado con reglas (`data/eval/offline_rfp.py`), que demuestra el flujo, no lo bien que clasifica.
