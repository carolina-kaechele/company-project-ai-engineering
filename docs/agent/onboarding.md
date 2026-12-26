# Agente de incorporaciones

Lleva a cada persona nueva por el mismo recorrido de 8 días hábiles: le enseña el material, comprueba que lo ha entendido, contesta sus dudas y se para donde tiene que decidir una persona.

```mermaid
flowchart TD
  A[1 · Bienvenida y trámites<br/>día 1] -->|RR. HH. lo marca| B[2 · Confidencialidad<br/>día 2]
  B -->|RR. HH. lo marca| C[3 · La empresa<br/>día 3]
  C -->|80 %| D[4 · Cómo operamos<br/>día 4] -->|80 %| E[5 · Tu función<br/>día 6]
  E -->|80 %| F[/Responsable directo/]
  F -->|rechaza, con comentario| E
  F -->|aprueba| G[6 · Cómo trabajamos<br/>día 7] -->|80 %| H[7 · Lineamientos<br/>día 7]
  H -->|100 %| I[8 · Accesos y cierre<br/>día 8] --> J[/Patricia Solís/]
  J -->|rechaza, con comentario| I
  J -->|aprueba| K((terminada))
```

Las etapas 3 a 7 no se pasan sin la comprobación. Si falla, enseña lo que ha fallado y repite **con otras preguntas**. Al segundo fallo avisa al responsable. Una duda se puede preguntar en cualquier etapa.

| Qué | Dónde |
|---|---|
| Etapas, plazos, accesos y puestos | `services/api/app/onboarding/catalog.py` |
| Grafo | `services/api/app/onboarding/graph.py` |
| Material oficial y preguntas | `docs/onboarding/`, leído por `material.py` |
| Dudas | `services/api/app/onboarding/questions.py` |
| Segundo plano, plazos y avisos | `services/api/app/onboarding/service.py` |
| Pantallas | `/mi-incorporacion` y `/incorporaciones` |

## Por qué un solo agente

En cada momento hay **una sola cosa que hacer** para esa persona. No hay trabajo que repartir ni especialistas que se consulten: lo difícil es no perder el hilo durante días. Un grafo con checkpoints resuelve justo eso. Con varios agentes habría que coordinar quién tiene el estado, y se podría abrir un acceso porque uno no sabía lo que otro esperaba.

El modelo solo contesta dudas. Corregir una comprobación, avanzar, contar plazos y pedir accesos es código: son reglas, y tienen que dar siempre lo mismo.

## Lo que no se puede perder

- Lo que llega (un trámite, unas respuestas, una decisión) se guarda en `onboarding_event` **antes** de tratarlo.
- El agente trabaja en segundo plano y guarda un checkpoint en cada paso, en disco. Un hilo por persona: `onboarding-{id}`.
- Si la API se para a mitad de un paso, al arrancar lo termina y sigue. No repite ni se salta nada.

## Quién aprueba

| Etapa | Quién | Cómo se comprueba |
|---|---|---|
| 1 y 2 | RR. HH. | Departamento. Nadie marca lo suyo |
| 5 | El responsable directo | Es esa persona, y sigue siendo supervisora de ese departamento |
| 8 | Patricia Solís | Supervisora de RR. HH. Un administrador de otro departamento no puede |

**Accesos:** hay una única puerta, `request_access`, para el agente y para las personas. Sin confidencialidad firmada y lineamientos superados responde 409 y dice qué falta.

## Dudas

Se buscan las secciones más parecidas entre las del material de su puesto. El modelo contesta solo con ellas y tiene que copiar la frase que lo demuestra. **Si esa frase no está en el documento, o da una cifra que no está, la respuesta no sale** y la duda le llega a RR. HH.

Son unas 35 secciones por puesto: un índice por palabras basta y no necesita otro servicio.

## Plazos

A las 18:00 de su oficina, de lunes a viernes. **No descuenta festivos.** La API los revisa cada diez minutos:

- 24 horas antes, recuerda a la persona.
- Al vencer, avisa a su responsable. Si es la confidencialidad, también a Patricia.

Cada aviso sale una vez, en la aplicación y por email si hay `RESEND_API_KEY`.

## Identidad y permisos del agente

En el registro de auditoría firma como `agente-incorporaciones`, un proceso. Solo puede hacer seis cosas, siempre sobre su incorporación: mostrar una etapa, completarla, cerrar, avisar al responsable, pedir los accesos de ese departamento y contestar una duda. No puede aprobar, marcar trámites, ver otras incorporaciones ni tocar usuarios.

## Datos sensibles

DNI, NIE, SSN, pasaporte, cuentas y salarios no tienen dónde guardarse: de los trámites solo hay su estado. Si alguien los escribe en un texto libre, se rechaza **antes** de guardarlo, de escribir en el log o de llegar al modelo (`app/sensitive.py`). Los checkpoints no llevan nombres ni correos.

El filtro reconoce formatos habituales. Un dato escrito con palabras ("cobro dos mil") se le escapa.

## Probarlo

```bash
cd services/api
uv run seed-onboarding          # Lucía (Valencia), Daniel (Miami) y Nora, bloqueada en la etapa 2
uv run pytest tests/test_onboarding.py -v
```

## Pendiente

- **El material es un borrador.** Sale del briefing, pero los objetivos de 90 días, el código de conducta y otros detalles no están en él: Patricia y cada responsable tienen que validarlo.
- **Tres puestos con material:** consultor de selección, SDR y agente de soporte. Para otro hacen falta su documento, sus preguntas y una línea en `POSITIONS`.
- **Las dudas no se han probado con el modelo real.**
- Pedir un acceso lo deja registrado. Darlo de alta en el ATS, HubSpot o el helpdesk lo hace Tecnología.
