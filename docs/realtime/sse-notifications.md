# Notificaciones de RFP en tiempo real (SSE)

Cuando se registra un ticket de RFP, el dashboard lo muestra solo.

> **Cuándo se avisa.** Cuando el [flujo de RFP](../../data/pipelines/rfp_intake/README.md) confirma que el PDF es una RFP y sabe de quién es. Lo que se descarta no avisa. `POST /rfp/tickets` registra una a mano, sin PDF, para probar el aviso.
>
> El evento usa los estados en inglés de su BRIEFING (`analyzing`); el ticket, los del Hito 9 (`analizando`).

## El stream

`GET /rfp/events`, con el mismo JWT que el resto de la API en `Authorization: Bearer …`:

```text
id: 341
event: rfp_ticket_created
data: {"ticket_id":"tkt_0341","rfp_id":"rfp_0127","client_name":"NubeSoft","client_hq":"Miami","services_requested":["soporte"],"status":"analyzing","created_at":"2026-07-24T14:32:00Z"}
```

- Un comentario `: keep-alive` cada 15 s.
- El stream se cierra cuando caduca el token que lo abrió.

## Reconexión y recuperación

| Paso | Dónde |
|---|---|
| Detecta la caída: corte, evento `offline` o 45 s sin recibir nada | `uis/backoffice/lib/sse.ts` |
| Reintenta a 1, 2, 4, 8, 16 y 30 s (±20 %), o al instante si vuelve la red | `backoffDelay()` |
| Envía `Last-Event-ID`; el servidor reenvía desde Supabase los tickets posteriores (máx. 100) | `ticket_stream()` en `services/api/app/routers/rfp.py` |
| Guarda los avisos por `ticket_id` y pide el listado: un ticket repetido no se pinta dos veces | `components/rfp/RfpTickets.tsx` |

El id del evento es `rfp_ticket.event_seq`, el orden en que se avisó, así que la recuperación funciona aunque la API se haya reiniciado.

## Probarlo

```bash
# Terminal 1: abre el stream
curl -N localhost:8000/rfp/events -H "Authorization: Bearer $TOKEN"
# Terminal 2: registra una RFP
curl -X POST localhost:8000/rfp/tickets -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"client_name":"NubeSoft","client_hq":"Miami","services_requested":["soporte"]}'
```

O en el backoffice: abre Inicio en una pestaña y sube una RFP en **Solicitudes RFP** desde otra.

| Prueba | Archivo |
|---|---|
| Cabeceras, evento con nombre, payload, JWT, recuperación, keep-alive | `services/api/tests/test_rfp_events.py` |
| Backoff, `Last-Event-ID`, sin duplicados, conexión muerta | `uis/backoffice/__tests__/rfp.test.ts` |
| Navegador real con la red cortada | `uis/backoffice/e2e/06-rfp.spec.ts` |

## Preguntas de diseño

**¿Una conexión por persona o una capa compartida?** Las dos: cada pestaña tiene su conexión, y todas escuchan un canal pub/sub en memoria (`app/services/pubsub.py`). Con 50 personas, un ticket se escribe una vez y se reparte a 50 colas, sin 50 consultas. Cada conexión es una corrutina, no un hilo. El límite es el proceso: con varios workers o servidores, el canal tiene que pasar a Redis.

**¿Cómo se recupera lo perdido sin duplicar?** Con `Last-Event-ID` y reenvío desde la base de datos. El servidor se suscribe antes de leerla, para que no haya un hueco entre lectura y directo, y descarta lo ya enviado por id. El cliente, además, une por `ticket_id`.

**¿Por qué SSE y no WebSockets?** El aviso va en una sola dirección. SSE es HTTP normal: usa la misma autenticación, pasa por los mismos proxies y trae los ids para recuperar. Dejaría de bastar si desde ese canal hubiera que responder, por ejemplo asignarse el ticket y que los demás lo vieran al momento. Para una acción suelta, un `POST` aparte sigue siendo suficiente.
