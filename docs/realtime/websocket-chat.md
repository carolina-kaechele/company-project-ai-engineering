# Chat de soporte por WebSocket

El agente de soporte (el mismo grafo, sin cambios en su lógica) responde token a token y se puede interrumpir a media respuesta.

## Contrato

`POST /chat/sessions` con `{"client_id": "…"}` crea la `ChatSession`. Después, `WS /chat/ws/{session_id}`:

| Sentido | Evento | Cuándo |
|---|---|---|
| → | `auth` | Primer mensaje, con el JWT del backoffice. También vale `?token=` |
| ← | `session_snapshot` | Al conectar: todo el historial, incluida la respuesta en curso |
| → | `user_message` | Pregunta. El servidor la reenvía a todos los conectados |
| ← | `token_chunk` | Un trozo de la respuesta, con `sequence` |
| → | `interrupt_requested` | Aborta. Con `new_input`, además pregunta otra cosa |
| ← | `generation_interrupted` / `generation_completed` / `generation_failed` | Fin del turno |
| ← | `error` | `busy`, `closed`, `invalid_event`, `wrong_session` |

Cierres: `4401` sin sesión válida o token caducado, `4404` si la conversación no existe o es de otra persona. El backoffice usa el mensaje `auth`, porque un token en la URL acaba en los logs.

## Piezas

| Qué | Dónde |
|---|---|
| Socket: autenticación, envío y recepción | `services/api/app/routers/chat.py` |
| Turnos, interrupción e historial | `services/api/app/services/chat.py` |
| Canal `chat.<session_id>` | `services/api/app/services/pubsub.py` |
| Tokens del modelo | `stream_answer()` en `data/pipelines/rag.py` |
| Cliente y reconexión | `uis/backoffice/lib/chat.ts` |

- **Modo de streaming `custom`** de LangGraph. `messages` solo ve modelos de LangChain, y el RAG usa el SDK de OpenAI.
- **`session_id` = `thread_id`** del grafo.
- **El productor no conoce las conexiones.** El agente corre en un hilo y publica en el canal. Si se cae el navegador, la respuesta se termina igual y llega en el siguiente `session_snapshot`.

## Pruebas

| Qué demuestra | Dónde |
|---|---|
| Contrato, tokens antes de que acabe el modelo, abort real, reconexión, JWT | `services/api/tests/test_chat_ws.py` |
| Eventos → pantalla, backoff, token fuera de la URL | `uis/backoffice/__tests__/chat.test.ts` |
| Interrumpir y perder la red en un navegador real | `uis/backoffice/e2e/07-soporte.spec.ts` |

En la prueba de abort, el modelo simulado tiene 200 palabras; al interrumpirlo en la quinta, se cierra con 6 como mucho.

## Preguntas de diseño

**¿Por qué WebSocket y no el SSE de la Parte 1?** Por la interrupción: el cliente tiene que hablar mientras el servidor sigue enviando, y los dos mensajes se tienen que ordenar en la misma conversación. SSE va en un solo sentido. Los tokens solos sí habrían cabido en SSE.

**¿Y si hay varios clientes en la misma sesión?** Hay un turno por sesión y un canal por sesión. El agente se ejecuta una vez y cada conexión recibe los mismos eventos (`test_dos_clientes_comparten_una_sola_generacion`). Un admin puede entrar en la conversación de otra persona para supervisarla.

**¿Cómo se separan el abort y `interrupt()` de LangGraph?** No se usa `interrupt()`: pausa el grafo a la espera de una persona, y aquí no hay nada que reanudar. El abort cierra el turno bajo un lock, de modo que no sale ni un token más, y cierra la conexión con el modelo en el siguiente token. El parcial se queda en el historial como `interrupted`, y la pregunta nueva abre otro turno con otro `message_id`.

## Límites

- Un solo proceso: el canal está en memoria. Con varios, haría falta Redis.
- El agente no recuerda mensajes anteriores: responde a cada pregunta por separado, igual que antes. Por eso "¿y la segunda?" no lo entiende.
