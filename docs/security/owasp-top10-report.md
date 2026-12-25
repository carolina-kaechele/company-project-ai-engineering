# Auditoría OWASP Top 10 — Nexova

Fecha: 25 de diciembre de 2026 · Rama: `feature/owasp-top10-audit`

**Resultado:** 5 vulnerabilidades críticas, todas corregidas y con una prueba que falla antes y pasa después. Queda por ejecutar el endurecimiento del VPS ([guía](./server-hardening.md)).

## Alcance

Se ha auditado lo que existe en este monorepo, contrastado con el inventario del BRIEFING:

| Del BRIEFING | En el monorepo |
|---|---|
| Agente de soporte outsourcing | Sí: `services/api/app/agent/` y su chat |
| RAG | Sí, pero sobre documentos comerciales. No hay RAG de candidatos |
| Dashboards | Sí: `uis/backoffice`. También `uis/website` y `uis/talent-pipeline-tracker` |
| Pipeline de selección (scoring de CV) | No existe |
| Agente de prospección comercial | No existe |
| Endpoints MCP | No existen. El proxy de modelos es el gateway de 4Geeks, un tercero |

Se usa la numeración de OWASP **2021**, que es la del BRIEFING. En la edición de 2025 cambian el orden y algunos nombres.

## Críticas

| | Vulnerabilidad | Qué permitía | Corrección |
|---|---|---|---|
| **C1** · A02 | La API arrancaba con cualquier `SECRET_KEY`, también `cambia-esto`, la del `.env.example` público | Firmar un token de otra persona. Los `id` de usuario se ven en `GET /inventory/orders` (`user_uuid`), así que bastaba con el de un admin | Mínimo 32 caracteres y variados, o no arranca (`app/config.py`). El ejemplo ya no trae valor |
| **C2** · A01 | `POST /users` era público | Que cualquiera desde internet se creara una cuenta y viera incidencias de clientes, proveedores e inventario, y borrara proveedores | Solo un admin da de alta (`app/routers/users.py`) |
| **C3** · A01 | El último análisis de incidencias se guardaba en una variable global | Descargar con `GET /api/incidents/results/export` el análisis de otra persona | Uno por usuario (`app/routers/incidents.py`) |
| **C4** · A07 | Cambiar o restablecer la contraseña no invalidaba los tokens | Que quien hubiera robado una sesión siguiera dentro tras el cambio | El token lleva la versión de la contraseña (`app/security.py`, `app/deps.py`) |
| **C5** · A05 | `docker-compose.yml` publicaba Qdrant en todas las interfaces, sin contraseña | Leer, cambiar o borrar la base de conocimiento, y con ella lo que responde el agente. Docker se salta `ufw` | Solo `127.0.0.1` |

**Reproducirlo:** cada ataque es un test de [`services/api/tests/test_owasp.py`](../../services/api/tests/test_owasp.py).

```bash
cd services/api && uv run pytest tests/test_owasp.py -v
```

[Antes: 9 fallan](./evidence/owasp-before.txt) · [Después: 10 pasan](./evidence/owasp-after.txt)

## Las diez categorías

✅ corregido aquí · 🟡 aplica, pendiente (ver abajo) · 🟢 revisado, sin hallazgos · — no aplica

| Categoría | Backend (`services/api`) | Frontend (`uis/`) | Agente (`app/agent`, `data/pipelines`) |
|---|---|---|---|
| **A01** Control de acceso roto | ✅ C2 y C3. 🟡 P1 | 🟢 `AuthGuard` solo oculta; quien decide es la API | 🟢 `/agent`, `/chat` y `/knowledge` exigen JWT. Traces y chats, solo de su dueño o un admin. 🟡 P1: las tools leen todos los tickets |
| **A02** Fallos criptográficos | ✅ C1. 🟢 bcrypt, tokens de recuperación guardados como hash. 🟡 P2 | 🟢 Ninguna clave en el código del navegador | 🟢 La key del gateway sale del entorno (`GEEKS_LLM_API_KEY`) y va por HTTPS |
| **A03** Inyección | 🟢 SQL siempre con parámetros (SQLModel); entradas validadas con Pydantic | 🟢 React escapa. El único `innerHTML` (`validation.js`) se usa para vaciar | 🟡 P3: inyección de instrucciones en el prompt |
| **A04** Diseño inseguro | 🟡 P4: sin límite de intentos | — | 🟡 P4: sin límite de llamadas al modelo |
| **A05** Configuración incorrecta | ✅ Cabeceras de seguridad. 🟢 Errores 500 sin detalles; CORS con lista. 🟡 P5 | ✅ `X-Frame-Options`, `frame-ancestors`, `nosniff` | ✅ C5. 🟢 Tools de solo lectura, sin permisos de escritura |
| **A06** Componentes vulnerables | ✅ `pyasn1`, `dnspython` y `opentelemetry-api` actualizados. 🟡 P6 | ✅ Backoffice: 0 en producción. 🟡 P6 | 🟢 `langgraph` y `openai`, sin avisos |
| **A07** Fallos de autenticación | ✅ C4. 🟢 El login no dice si el email existe. 🟡 P4 | 🟡 P7: token en `localStorage` | 🟢 El WebSocket exige JWT, comprueba el origen y se cierra al caducar el token |
| **A08** Integridad | 🟢 `uv.lock`; nada se deserializa con `pickle` | 🟢 `package-lock.json` y `npm ci`; el workflow solo tiene lectura | 🟢 El plan del modelo se valida con un esquema cerrado |
| **A09** Registro y monitorización | 🟡 P8: no queda registro de logins fallidos ni de cambios de permisos | — | 🟢 Un trace por corrida, consultable |
| **A10** SSRF | 🟢 Ninguna petición a una URL enviada por el usuario | — | 🟢 El agente no abre URLs; las del gateway y Qdrant salen del entorno |

## Pendiente

| | Qué | Gravedad | Plan |
|---|---|---|---|
| P1 | Todos los usuarios ven los datos de todos los departamentos | Alta | Proyecto Roles y Permisos |
| P2 | El VPS sirve por HTTP | Alta | `harden-vps.sh` cierra esos puertos; después, dominio y TLS |
| P3 | Inyección de prompts | Alta | Proyecto Prácticas Seguras (NIST) |
| P4 | Sin límite de peticiones en login, recuperación y modelo | Alta | NIST y Endurecimiento de Seguridad |
| P5 | Contenedores como root y con `--reload` | Media | PR #17, donde están los Dockerfile |
| P6 | `python-jose` y `ecdsa` tienen avisos sin versión corregida. No son explotables aquí: solo se acepta HS256 y la clave no es pública. Quedan avisos en dependencias de desarrollo (tests y build) | Baja | Cambiar a PyJWT |
| P7 | Un XSS podría leer el token | Media | Cookie `HttpOnly`. Hoy caduca a los 30 min |
| P8 | Sin registro de seguridad | Media | Proyecto Registro de Auditoría |

## Lo que cambia al actualizar

- **`SECRET_KEY`**: si la de tu `.env` tiene menos de 32 caracteres, la API no arrancará. Genera otra con `openssl rand -hex 32`. Habrá que volver a iniciar sesión.
- **Cuentas**: revisa en `GET /users` si hay alguna creada mientras el alta era pública.
