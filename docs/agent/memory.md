# Memoria del agente de soporte

El agente propone recordar algo, una persona decide y queda registrado. Es el [mismo agente](./support-agent.md), con tres nodos más.

```mermaid
flowchart LR
  M[mensaje] --> Q{¿propuesta sin contestar?}
  Q -->|sí| S[settle_memory: clasifica la decisión] --> C
  Q -->|no| C[choose_sources: fuentes y ¿algo que recordar?]
  C --> R[recall_memory: añade lo que ya se sabe] --> A[responde] -->|hay propuesta| P[propose_memory: pregunta]
```

| Qué | Dónde |
|---|---|
| Leer y escribir memoria: la única puerta | `services/api/app/agent/memory.py` |
| Tablas | `services/api/app/memory_models.py` |
| Verla y olvidarla | `/memoria` en el backoffice, `/agent/memory` en la API |

## Arquitectura elegida: tabla en PostgreSQL

Lo que recuerda son frases cortas y pocas: un SLA que cambió, qué prefiere un cliente. Se guardan en `agent_memory`, en el Supabase que ya se usa, y se buscan por las palabras del asunto.

| Opción | Por qué no |
|---|---|
| Base vectorial | Con 100 frases por departamento no aporta, y acercaría la memoria a los documentos de la empresa. **La colección de Qdrant no se toca** |
| Redis | Otro servicio que mantener, sin la transacción que guarda la memoria y su registro a la vez |
| Grafo de conocimiento | No hay relaciones que recorrer |
| Fine-tuning | Caro, lento y no permite olvidar |

**Una por departamento, sin separar por línea de negocio.** Los 30 agentes de Roberto necesitan compartir lo que uno corrige, y Ventas no tiene por qué verlo. Cada departamento ya corresponde a una línea de negocio, así que otra división solo la partiría en trozos pequeños.

## Cuándo propone

La misma llamada que elige las fuentes devuelve un campo `memory_proposal`, casi siempre vacío. No hay una segunda llamada ni otro agente: es el mismo modelo mirando el mismo mensaje.

| Sí | No |
|---|---|
| "En realidad los tickets de nómina para retail ahora se resuelven en 24 horas" | "¿Cuántos tickets abiertos hay ahora mismo?" |
| "Ese cliente de finanzas siempre pide que le confirmemos por email" | "Perfecto, gracias por la explicación." |
| "Los urgentes de contrato premium van directos a un agente senior" | "Resume este ticket en dos líneas para el reporte de Laura." |

Si el modelo falla, no propone nada.

### Lo que nunca entra

Lo comprueba el código, no el modelo, al proponer y también al guardar un cambio de la persona (`forbidden()`):

- Datos de candidatos: CV, calificaciones, entrevistas
- Salarios
- Lo que solo vale para un ticket
- Datos personales: email, teléfono, DNI
- Instrucciones para el agente

Además, un número que la persona no ha escrito descarta la propuesta: se lo habría inventado el modelo.

## Cómo se decide

El siguiente mensaje se clasifica contra la propuesta: `approve`, `reject`, `edit` o `unclear`, con su confianza.

- **En la duda, no se guarda:** si cambia de tema, si la confianza es menor de 0,7, si el modelo falla o si pasan 24 horas.
- **Una pendiente a la vez.** Lo garantiza un índice único en la base de datos.
- **Si además pregunta algo,** se responde en el mismo turno.
- **Si se interrumpe la respuesta,** no queda una propuesta que nadie ha visto: es el último paso.

Todas quedan en `memory_proposal`, aprobadas o no: qué se propuso, el mensaje que la originó, el que la decidió, quién y cuándo. Guardar la memoria y cerrar su registro es una sola transacción.

## Qué olvida

| Regla | Por qué |
|---|---|
| Un asunto, una memoria: la nueva sustituye a la anterior | Un SLA que cambia dos veces no puede dejar dos respuestas |
| 90 días sin usarse | Lo que nadie consulta en un trimestre ya no es un patrón. Usarla la mantiene viva |
| 100 por departamento | Al pasarse, sale la que lleva más tiempo sin usarse |
| Un supervisor puede olvidar cualquiera | Para deshacer un error al momento |

## Si alguien intenta engañarla

- La memoria **no entra en el prompt**: se muestra como "Nota del equipo", con quién la dijo y cuándo, al lado de lo que dicen los documentos. No puede cambiar lo que responde el modelo.
- Solo llega a su departamento.
- Quien la aprobó queda registrado, y un supervisor puede borrarla.

Lo que no evita: un empleado puede aprobar un dato falso. Se verá con su nombre hasta que alguien lo olvide.

## Dos ciclos completos

Son tests, y también se ejecutan en el navegador (`uis/backoffice/e2e/12-memoria.spec.ts`).

**Aprobado** · `test_ciclo_aprobado_se_refleja_en_otra_conversacion`
> **Ana:** En realidad los tickets de nómina para clientes de retail ahora se resuelven en 24 horas, no en 48…
> **Agente:** ¿Quieres que recuerde esto para la próxima vez? «Los tickets de nómina de clientes de retail se resuelven en 24 horas»
> **Ana:** Sí, guárdalo
> **Agente:** Hecho, lo recordaré: …
>
> *Otra conversación, otra persona:*
> **Luis:** ¿En cuánto se resuelven los tickets de nómina de un cliente de retail?
> **Agente:** Nota del equipo (ana@example.com, 26/12/2026): Los tickets de nómina de clientes de retail se resuelven en 24 horas

**Rechazado** · `test_ciclo_rechazado_no_cambia_nada_y_deja_rastro`
> **Ana:** No, déjalo
> **Agente:** De acuerdo, no lo guardo.
>
> La memoria sigue vacía y la propuesta consta como `rejected`.

```bash
cd services/api && uv run pytest tests/test_memory.py -v
```

El modelo se sustituye por respuestas fijas. **Falta comprobar con el modelo real** que propone cuando debe: eso depende del prompt.
