# Progress

_Última actualización: 2026-12-26 · rama `feature/financial-close`_

## Hecho

- **Hito 1:** `uis/website` publicada en GitHub Pages. El script de la skill `verify-website-literals` da 58/58 literales correctos.
- **Hito 2:** `packages/shared` con tipos de dominio y utilidades; se verifica con `npm run typecheck`.
- **Hito 3:** `uis/talent-pipeline-tracker` (listado con filtros, búsqueda, detalle con PATCH, notas, alta y edición). Ya está en `main`.
- **Hito actual, Fase 1:** `memory-bank/`, `AGENTS.md` raíz, `CLAUDE.md` reducido a `@AGENTS.md`, `.agents/rules/` (`website`, que aplica por patrón de archivo, y `nexova-domain`, siempre activa), la skill `.agents/skills/verify-website-literals/` y `CONTEXT.es.md` reducido a una línea que remite a `CONTEXT.md`.

- **Hito actual, Fase 2:**
  - `uis/website` en Astro con componentes reutilizables. Da 58/58 literales en las builds local y con base de Pages. Dev toolbar de Astro desactivada.
  - `.github/workflows/deploy-website.yml`.
  - `uis/backoffice` en Next.js 16.3.8, con su dashboard de bienvenida y su README. `suppressHydrationWarning` solo en `<html>` y `<body>`: el aviso de hidratación lo provocaba una extensión del navegador (en incógnito no aparece).
  - Tabla de apps en `uis/README`.
- **Hito actual, Fase 3:**
  - Flujo pre-commit de `AGENTS.md` ejecutado antes de cada commit, sin fallos.
  - Website (4321) y backoffice (3001) arrancados con `npm run dev`: responden 200 y no hay errores en la consola del servidor.
  - Commits `feat:`/`chore:`/`docs:` subidos a `feature/agent-memory-bank`.
  - PR #3 (`feature/agent-memory-bank`) mergeada en `main` el 2026-10-16.
  - GitHub Pages se despliega con GitHub Actions (Settings → Pages → Source: "GitHub Actions").
- **Backend `services/api`, ticket AUTH-01 (autenticación JWT stateless), rama `feature/auth-api`:**
  - Configuración con pydantic-settings desde `services/api/.env` (`SECRET_KEY` obligatoria) y `.env.example`.
  - Contraseñas con bcrypt (libpass) y tokens JWT con python-jose (`sub` = id del usuario, `exp`).
  - Usuarios y perfiles en TinyDB, en `data/auth.json`, separados de `data/suppliers.json`. El id de usuario es un uuid4 en string, al que otros módulos se refieren como `user_uuid`.
  - Capa de servicios en `app/services/` (`users.py`, `profiles.py`), sin `HTTPException`.
  - Routers `/auth` (login y `me`), `/users` y `/profiles/me`. `incidents` y `suppliers` quedan protegidos; `/api/health` sigue siendo pública.
  - `GET /users` es solo para admin. En `/users/{id}` el permiso (propio o admin) se comprueba antes que la existencia: 403, nunca 404, para un no-admin.
  - Script `create-admin` (`app/create_admin.py`) para crear el primer admin o promover y reactivar uno existente.
  - Sección "Autenticación" en `services/api/README.md`: variables, admin inicial, flujo en `/docs`, rutas, errores y limitaciones.
  - Verificado a mano levantando uvicorn en proceso con TinyDB en memoria: 40 comprobaciones de rutas y códigos de estado, y los casos de `create-admin`.
  - PR #7 (`feature/auth-api`) mergeada en `main` el 2026-10-25.
- **Frontend `uis/backoffice`, ticket AUTH-02 (login, registro y perfil contra la API), rama `feature/auth-frontend` (creada desde `feature/auth-api`):**
  - Route groups: `app/layout.tsx` solo con `<html>`, `<body>` y el skip-link; `app/(panel)/layout.tsx` con `AuthGuard`, `Sidebar` y cabecera; `app/(auth)/layout.tsx` para login y registro. Inicio, `incidencias/` y `proveedores/` se movieron a `(panel)` sin cambiar sus URLs.
  - Token en `localStorage` (clave `nexova_token`) con `getToken`/`setToken`/`clearToken` e `isTokenValid()` en `lib/auth.ts`.
  - `AuthGuard` en cliente (sin middleware de Next): no pinta el panel hasta comprobar el token y, si no es válido, hace `router.replace("/login")`. El estado del token se lee con `useSyncExternalStore` (`lib/useTokenStatus.ts`).
  - `apiFetch` (`lib/api.ts`) añade `Authorization: Bearer <token>`. Ante un 401 fuera de `/auth/login`, borra el token y redirige a `/login`. `lib/incidents.ts` y `lib/suppliers.ts` lo usan sin cambiar sus mensajes de error; `API_URL` pasa a `lib/api.ts`.
  - Cliente de auth, usuarios y perfil en `lib/account.ts`. El login va en form-urlencoded (`username` = email).
  - `/login` y `/register` accesibles (`label`, `aria-invalid`, errores en `role="alert"`). El registro hace `POST /users` y después login con las mismas credenciales. Los 422 se muestran por campo y el 409 en el campo email. Con un token válido, ambas páginas redirigen a `/`.
  - `/account/profile`: email en solo lectura (`GET /auth/me`) y nombre, teléfono y dirección con `PUT /profiles/me`. Un campo vacío se envía como `null` para vaciarlo.
  - Sidebar con enlace "Mi perfil" y `LogoutButton` (`clearToken` + `router.replace("/login")`).
  - `npm run lint` y `npm run build` sin errores. Verificado a mano contra services/api: redirección sin sesión, validación del registro (contraseña corta y email duplicado), registro + login automático, proveedores e incidencias con Bearer, perfil, token manipulado → /login, logout y login fallido.
  - `uis/website` (Astro) no se toca: es pública y no tiene autenticación.
- **Frontend `uis/talent-pipeline-tracker`, ticket AUTH-02 (login y rutas protegidas), misma rama, con confirmación explícita para tocar la carpeta protegida:**
  - Protección contra la API de Nexova (`NEXT_PUBLIC_AUTH_API_URL`, por defecto `http://localhost:8000`, documentada en el README). Las llamadas a la API de 4Geeks (`services/records.ts` y `services/notes.ts`) no cambian y no llevan el token.
  - `lib/auth.ts` y `lib/useTokenStatus.ts` copiados del backoffice (misma clave `nexova_token`; cada origen tiene su propio `localStorage`, así que el tracker tiene su propio `/login`). `lib/authApi.ts` con `login()` y `getMe()`; un 401 en `getMe()` borra el token y redirige a `/login`.
  - `AuthGuard` en cliente: comprueba `exp` en local y lo confirma con una sola llamada a `GET /auth/me`, cuyo resultado comparte con la cabecera mediante `useMe()`. Si algo falla, borra el token y manda a `/login`.
  - Route groups: `app/(app)/layout.tsx` con `AuthGuard` y una cabecera con el email del usuario y `LogoutButton`; inicio y `candidates/` se movieron a `(app)` sin cambiar sus URLs. `/login` en `app/(auth)/login`, con enlace al registro del backoffice (`http://localhost:3001/register`).
  - Verificado a mano contra services/api: redirección sin sesión, login fallido con mensaje genérico, login correcto con listado, detalle, nueva y editar, token manipulado → /login, logout y enlace al registro del backoffice.
- **Ticket AUTH-03 (recuperación y cambio de contraseña), rama `feature/password-reset`:**
  - API:
    - Variables `RESEND_API_KEY` (opcional: sin ella no se envía nada y queda un aviso en los logs), `EMAIL_FROM` (por defecto `onboarding@resend.dev`), `FRONTEND_URL` (por defecto `http://localhost:3001`) y `RESET_TOKEN_EXPIRE_MINUTES` (30). Documentadas en `.env.example` y en el README.
    - Tabla `password_reset_tokens` en `auth.json`, con `user_id`, `token_hash` (sha256), `expires_at` y `used_at`. Su acceso está en `app/services/password_reset.py`. El email (HTML y texto) se envía con el SDK de resend desde `app/services/email.py`.
    - `POST /auth/forgot-password` responde siempre 200 con el mismo mensaje. La búsqueda del usuario, el token y el envío van en `BackgroundTasks`, para que el tiempo de respuesta no delate si el email existe. Pedir un enlace invalida los anteriores, y los usuarios desactivados no reciben enlace.
    - `POST /auth/reset-password`: 400 si el token no existe, ha caducado o ya se usó.
    - `POST /auth/change-password`: protegida. 400 si la contraseña actual no es correcta, e invalida los enlaces pendientes.
  - Backoffice:
    - `forgotPassword`, `resetPassword` y `changePassword` en `lib/account.ts`, no en `lib/auth.ts`, para evitar el ciclo `auth → account → api → auth`.
    - Páginas `/forgot-password`, `/reset-password` (con `useSearchParams` dentro de `<Suspense>`) y `/account/change-password`, con su enlace en el Sidebar.
    - El login enlaza a "¿Olvidaste tu contraseña?" y muestra un aviso con `?reset=ok`: la página lee `searchParams`, así que `/login` pasa a ser dinámica.
  - `npm run lint` y `npm run build` del backoffice sin errores. La API arranca con uvicorn. 22 comprobaciones de los tres endpoints en proceso, con TinyDB en memoria y el envío sustituido, y 10 con Invoke-RestMethod contra la API arrancada con uv.
  - Prueba manual de extremo a extremo correcta (2026-10-26):
    - email real recibido en la cuenta de Resend;
    - el token anterior queda invalidado al pedir uno nuevo;
    - reset por enlace, token de un solo uso y reset sin token;
    - login con la contraseña nueva;
    - change-password con sus validaciones;
    - forgot-password sin `RESEND_API_KEY`: 200 y aviso en los logs.
  - PR #9 (`feature/password-reset`) mergeada en `main`.
- **Ticket AUTH-088 (batería de tests de autenticación) y extras API-042 y FE-019, rama `feature/auth-tests`, commits locales sin push:**
  - Plan, comandos, casos añadidos, bugs y cobertura en `services/api/TESTING.md`.
  - pytest: `test_login`, `test_token`, `test_register`, `test_password_reset`, `test_change_password` (AUTH-088), `test_suppliers_api` y `test_profiles_api` (API-042). 118 tests correctos.
  - Cobertura del módulo de auth: 94 % (objetivo 70 %). Proveedores y perfiles: 100 % (objetivo 60 %).
  - **Bug corregido:** la API aceptaba JWT sin `exp`. Detectado por `test_me_token_sin_exp_es_401` (commit `65433eb`, falla contra el código anterior) y corregido con `options={"require_exp": True}` en `app/deps.py` (commit `2491a37`).
  - Jest en `uis/backoffice` (`npm test`): `auth.test.ts`, `api.test.ts`, `errors.test.ts`, 51 tests. `lib/auth.ts` al 100 %. Ningún `xfail` ni `test.failing`.

- **Hito 5 — Backend: inventario con ORM y doble base de datos (ticket NXV-0201), rama `feature/inventory-orm` (sale de `feature/performance-audit`; PR #10 y #11 sin mergear).** Fuente de verdad: `docs/CONTEXT-inventory-nexova.md` (copia literal de `05-backend-development/nexova-BRIEFING.es.md` del syllabus).
  - TinyDB sigue para auth; inventario (`Asset`, `AssetEntry`, `AssetExit`) en Supabase con SQLModel. `DATABASE_URL` obligatoria en `services/api/.env`.
  - `app/models.py` (ORM) y `app/schemas.py` (Pydantic) separados; `app/models.py` de proveedores renombrado a `app/supplier_models.py`.
  - Router `/inventory` con auth en todas las rutas, stock calculado en la consulta, 400 literal del BRIEFING antes de escribir, `FOR UPDATE` en salidas, FK y `CHECK` en la BD, sin N+1.
  - `uv run seed-inventory` (idempotente). Stock sembrado: 12 / 8 / 0 / 4 / 16 / 0.
  - `uv run pytest`: 148 tests correctos (30 de inventario), también contra PostgreSQL 16 local con `TEST_DATABASE_URL`. Prueba manual con uvicorn + PostgreSQL: seed, stock, 400 y 422.
  - Verificado contra Supabase el 2026-11-09: conexión, admin de pruebas, `seed-inventory` (6 activos, 5 entradas y 3 salidas) y prueba manual de los endpoints (stock, 400, 422, 401). PR #13 (`feature/inventory-orm`) mergeada en `main`.

- **Hito 7 — RAG y Base de Conocimiento, rama `feature/rag-knowledge-base` (desde `main`).** Fuente de verdad: `07-trainning-rag/nexova-BRIEFING.es.md` del syllabus. Diseño: `docs/rag/rag-design.md`.
  - Corpus: los 4 documentos de `00-general-contexts/nexova/` copiados a `docs/company-knowledge-base/`.
  - `data/process/rag.py`: `setup()` (limpiar y recargar + IDs UUIDv5), chunking por bloques semánticos (14 chunks, ≥ 3 por documento) y `embed()` con `pplx-embed-v1-0.6b` del gateway de 4Geeks. Colección `nexova_knowledge`, distancia coseno.
  - `data/pipelines/rag.py`: `retrieve()` con `min_score`, `generate_answer()` (voz de vendedor, restricciones del BRIEFING, línea `Fuente:`) con `deepseek-v4-flash`, y `query()` = `retrieve()` + `generate_answer()`.
  - `POST /knowledge/query` (router `knowledge`, con token) devuelve solo `{answer}`; 503 genérico si falla el pipeline. Dependencias `qdrant-client`, `openai` y `python-dotenv` en `services/api` (con `uv add`).
  - Backoffice: página `/conocimiento` ("Asistente comercial") con estados de carga y error; `apiFetch` acepta un timeout propio.
  - Qdrant en `docker-compose.yml` de la raíz (solo ese servicio; se fusionará con el compose de #infra-40).
  - Tests: `tests/pipelines/test_rag.py` (16), `services/api/tests/test_knowledge_api.py` (4) y `uis/backoffice/__tests__/knowledge.test.ts` (4).
  - Eval: `data/eval/test-queries.json` (13 preguntas del dominio + 4 fuera de dominio) y `data/eval/recall_at_3.py`.
  - Ejecución real (4 dic 2026, Qdrant embebido con `QDRANT_PATH`): 14 chunks, vectores de 1024 dimensiones, **Recall@3 = 100%** (13/13, todas en 1.ª posición). `min_score` = 0,35. Generación con `deepseek-v4-flash`, porque el gateway rechaza `glm-5.3-flash` aunque aparezca en la lista de modelos. Respuestas de ejemplo en `data/eval/rag-sample-answers.md`.

- **Agente de soporte con LangGraph, parte 1, rama `feature/langgraph-agent-base` (desde `feature/rag-knowledge-base`, PR #32).** Diseño: `docs/agent/support-agent.md`. Grafo en `services/api/app/agent/`, `POST /agent/query`, checkpoints en SQLite, traces en JSON y 5 evals en `tests/pipelines/`. Pendiente: grabar los traces con el modelo real (`scripts/record_agent_traces.py --live`).
- **Agente, parte 2 (tools), rama `feature/langgraph-external-tools`.** Tools de solo lectura para tickets e inventario (en proceso, timeout de 4 s, fallback), elección de fuentes en `planner.py` y 6 evals más.
- **Notificaciones SSE de RFP, rama `feature/sse-notifications`.** `GET /rfp/events`, `Last-Event-ID`, backoff y pub/sub en memoria (`app/services/pubsub.py`). El Hito 9 no está en el repo: solo se han creado las tablas `rfp` y `rfp_ticket`, su alta y su listado. Diseño: `docs/realtime/sse-notifications.md`.
- **Chat de soporte por WebSocket, rama `feature/websocket-chat`.** `WS /chat/ws/{session_id}`, tokens en directo, abort real, historial en Supabase (`chat_session`, `chat_message`) y página `/soporte`. Los e2e arrancan la API con `data/eval/offline_backend.py`. Diseño: `docs/realtime/websocket-chat.md`.
- **Auditoría OWASP Top 10, rama `feature/owasp-top10-audit`.** Informe en `docs/security/owasp-top10-report.md`: 5 críticas corregidas (clave JWT débil, alta pública, análisis compartido entre usuarios, tokens vivos tras cambiar la contraseña y Qdrant público). `POST /users` pasa a ser solo para admin y `SECRET_KEY` exige 32 caracteres. **Pendiente de ejecutar en el VPS:** `infra/harden-vps.sh`.
- **Prácticas seguras de IA (NIST), rama `feature/nist-security-practices`.** Informe en `docs/security/nist-report.md`. Detección de inyección (`app/agent/guardrails.py`), 20 preguntas/min por persona, tabla `agent_action` y confirmación para acciones irreversibles. Pendiente fuera del código: contrato de encargado del tratamiento con el gateway.
- **Roles y permisos, rama `feature/roles-permissions`.** Rol (qué hace) y departamento (qué ve) independientes, en `app/access_catalog.py` y `app/permissions.py`. Notas internas (`/internal-reports`), página `/admin/acceso` y `uv run seed-access`. Los usuarios antiguos que no son admin quedan sin departamento hasta que se les asigne. Diseño: `docs/security/roles-and-departments.md`.
- **Registro de auditoría, rama `feature/audit-log`.** Tabla `audit_log` de solo escritura (trigger + cadena de hashes), página `/auditoria`, `uv run seed-audit`. Pendiente: que el tracker (carpeta protegida) notifique los accesos a candidatos en `POST /audit/candidate-events`. Diseño: `docs/security/audit-log.md`.
- **Login con LinkedIn para candidatos, rama `feature/federated-auth`.** Portal en `/candidatos` (backoffice), cuentas con `audience = candidate` sin acceso al panel, `uv run seed-candidates`. Pendiente: crear la app en LinkedIn y poner `LINKEDIN_CLIENT_ID` y `LINKEDIN_CLIENT_SECRET`. Diseño: `docs/security/federated-auth.md`.
- **Endurecimiento, rama `feature/security-hardening`.** Límites con 429 en login, recuperación y escrituras (`app/services/rate_limit.py`), tope de tamaño de las peticiones (`app/body_limit.py`), contraseña actual para cambiar las credenciales propias y rotación de `SECRET_KEY` con `SECRET_KEY_PREVIOUS`. Informe: `docs/security/hardening-report.md`.
- **Servidor MCP, rama `feature/mcp-oauth-tools`.** `mcps/company-tools` (puerto 8010, FastMCP + MCP Auth): tickets e inventario de solo lectura. La API emite los tokens (`app/services/oauth.py`, `uv run setup-mcp`). El agente consulta tickets e inventario solo por ahí: sin el servidor en marcha responde que no puede confirmarlo. Pendiente: probarlo en MCP Playground desde Codespaces.
- **Memoria del agente, rama `feature/agent-memory`.** Propone, la persona decide y queda registrado (`app/agent/memory.py`, tablas `agent_memory` y `memory_proposal`, página `/memoria`). Una memoria por departamento. Diseño: `docs/agent/memory.md`.
- **Harness del agente, rama `feature/agent-guardrails`.** System prompt propio de Soporte (`app/agent/prompts.py`) y capas de entrada, documentos y salida (`app/agent/harness.py`). Resumen en `GET /agent/guardrails`. Diseño y pruebas de abuso: `docs/agent/harness.md`.
- **RFP parte 1, rama `feature/rfp-intake`.** Subir el PDF en `/rfp`, clasificar y repartir por departamento (`data/pipelines/rfp_intake`). `rfp_ticket` pasa a los estados en español del BRIEFING del Hito 9; `upgrade_rfp_tables()` actualiza las tablas que ya existan.
- **RFP parte 2, rama `feature/rfp-response-generation`.** Un borrador por departamento con tres evaluadores y hasta 3 intentos (`drafting.py`, `evaluators.py`). Las reglas del BRIEFING §5 son código.
- **RFP, parte 3 (aprobación y cierre):** `data/pipelines/rfp_intake/{approval,conflicts}.py`. Un hilo de LangGraph por departamento, con checkpoints en SQLite, pausado con `interrupt` hasta que firma su supervisor en `/aprobaciones`. Conflictos del BRIEFING §7 con reglas fijas. Documento final cuando firman todos. Falta probarlo con el modelo real.
- **Agente de incorporaciones:** `services/api/app/onboarding/` y `docs/onboarding/` (material y preguntas). Ocho etapas, un hilo por persona, plazos revisados cada 10 minutos por la propia API. `/mi-incorporacion` y `/incorporaciones`. Semilla: `uv run seed-onboarding`. El material es un borrador: lo tiene que validar Patricia. Falta probar las dudas con el modelo real.
- **Precios y contratos de proveedores:** `services/api/app/contracts/`, un supervisor y dos especialistas. `/contratos`. Datos: `uv run seed-contracts`. Lo que se revisa solo está en `app/monitor.py`. No se envía nada a proveedores. Falta probar la lectura de contratos con el modelo real.
- **Cierre financiero mensual:** `services/api/app/closing/`. Se hace solo el tercer día hábil a las 06:00 (`app/monitor.py`), lo aprueba Tom Reeves en `/cierre` y se envía a la dirección. Datos: `uv run seed-close`. Falta probar las hipótesis con el modelo real.

## En curso / próximos pasos

- **Hito 5 — Backoffice: interfaz de inventario, rama `feature/inventory-backoffice` (sale de `feature/inventory-orm`, ya en `main`).** Enunciado: `content/projects/ai-eng-inventory-management-backoffice/` del syllabus.
  - Rutas `/inventory/products`, `/inventory/orders/inbound`, `/inventory/orders/outbound` y `/inventory/orders` dentro de `(panel)` (AuthGuard), enlazadas en el Sidebar. Son las del README sin el prefijo `/backoffice`, porque la app ya es el backoffice; `next.config.ts` redirige (308) `/backoffice/inventory/:path*` a `/inventory/:path*`, así que las URLs del README también funcionan.
  - `lib/inventory.ts` es la única capa de `/inventory` (reutiliza `apiFetch`), con tipos en `types/inventory.ts`. `NEXT_PUBLIC_INVENTORY_API_URL` es opcional y recae en `NEXT_PUBLIC_API_URL`.
  - Los 4xx de inventario salvo 401 y 422 (400 de negocio, 404, 409) muestran el `detail` de texto de la API (excepción documentada a la regla de no mostrarlo), con el texto fijo como respaldo; 401 y 5xx, siempre texto fijo; los 422 son legibles por campo.
  - Los e2e (`05-inventario`) usan un SQLite temporal; `start-api.mjs` crea un admin de test y siembra con `seed-inventory`.
  - Verificado el 2026-11-10: lint, build, Jest (88 tests) y `npm run test:e2e` (27 tests, SQLite temporal). Capturas en `docs/screenshots/inventory-backoffice/`. `mockApi` (e2e) solo intercepta el origen de la API, para no capturar páginas del backoffice con la misma ruta.
  - Prueba manual con la API contra Supabase y `npm run dev`: listado 12 / 8 / 0 / 4 / 16 / 0 y salida de 999 uds. → 400 junto a la cantidad, sin escribir nada (8 órdenes antes y después).
  - Rama subida a `origin/feature/inventory-backoffice`; falta abrir el PR contra `main`.

- **Gestor de Incidencias Centralizado, rama `feature/incident-manager`.** Fuente de verdad: `docs/CONTEXT-incident-manager-nexova.md`.
  - Fase 1 (capa de datos y seed) hecha, en dos commits (`refactor(shared)` y `feat(incidents)`), sin push:
    - `packages/incidents_core` movido a `packages/shared/incidents_core` con `git mv`, con confirmación explícita. `pyproject.toml`, `uv.lock` y `requirements.txt` actualizados; este último estaba desactualizado desde AUTH-03 (le faltaba `resend`). `analyze.py` sigue dando 100 / 96 / 4 y la API arranca.
    - `incidents_core/incident_model.py`: `Literal` y diccionarios valor → etiqueta (`STATUSES`, `ORIGINS`, `CATEGORIES`, `BRANCHES`), `ALLOWED_TRANSITIONS`, mapas CSV → modelo, `MAPPING_ERRORS` y `csv_row_to_incident()`.
    - `app/incident_models.py` (`IncidentCreate` sin status ni fechas, `Incident`) y `data/incidents.json` con las tablas `incidents` e `incident_seed_log`.
    - `scripts/seed_incidents.py`: idempotente por `ticket_id`, que se guarda en `incident_seed_log` y no en la incidencia. El informe solo muestra contadores y etiquetas.
    - Verificado sobre una TinyDB temporal (no la de desarrollo): open 27, resolved 56, discarded 13; technical_failure 49, process_error 35, client_complaint 12. La segunda ejecución inserta 0 y la salida no contiene emails.
  - Fase 2 (endpoints en `services/api`) hecha, en el commit `feat(incidents): add incident management endpoints and error handling`, sin push:
    - `app/services/incidents.py`: alta (siempre en `open`, uuid4, fechas UTC), listado con filtros y más recientes primero, detalle, `incidents_summary()` (todas las claves aunque valgan 0) y `change_status()` con `ALLOWED_TRANSITIONS`, `InvalidTransitionError` y un `Lock`.
    - Rutas en `app/routers/incidents.py`: `POST`/`GET /api/incidents`, `GET /summary` (declarada antes que `/{incident_id}`), `GET /{incident_id}` y `PATCH /{incident_id}/status`. `/analyze` y `/results/export` no cambian.
    - `app/errors.py`: los errores de validación de las rutas del gestor son 400 con `{"detail": "Datos no válidos", "code": "validation_error", "errors": [{field, code, message}]}` y mensajes en español. Por el soporte bilingüe, cada error lleva un `code` estable en inglés (`required`, `invalid_choice` con `allowed`, `empty_text`, `extra_field_not_allowed`, `invalid_json`…). Los errores propios usan `ApiError`: `not_found` e `invalid_transition` (con `from`, `to` y `allowed`). El resto de rutas, incluidas `/analyze` y `/results/export`, conserva el 422 de FastAPI. Cualquier excepción no controlada da 500 con mensaje genérico, de forma global. La captura un middleware HTTP registrado antes de `CORSMiddleware`, que queda por dentro de CORS: el 500 lleva `access-control-allow-origin` y el frontend puede leerlo. El traceback va al log con `logger.exception`, y el handler de `Exception` se mantiene como red de seguridad.
    - Verificado con `TestClient` y TinyDB en memoria, sin tocar `services/api/data/`: 33 casos correctos, comprobando también el `code` de cada error. Entre ellos: validación 400 por campo, lista y summary vacíos, summary tras el seed (27/56/13, 49/35/12, customer 96, central 96), filtros, 404, transiciones válidas e inválidas, 401, 500 sin traceback y con `access-control-allow-origin` para el origen del backoffice, y los 422 de `/users`, `/auth/login`, `/profiles/me` y `/analyze`. Ninguna respuesta contiene `customer_email` ni emails.
  - Fase 3 (frontend en `uis/backoffice`):
    - **Decisión: sin soporte bilingüe.** El CONTEXT pide respetarlo "si has implementado soporte bilingüe en hitos anteriores", y no existe en ningún app ni rama del repo. Todo el gestor está en español, como el resto del backoffice. Los errores de la API se traducen por `code` en un único diccionario en español (`lib/incidents.ts`), para que el bilingüe se pueda añadir en el futuro sin tocar la API. No hay selector de idioma ni hook de locale.
    - Rutas:
      - `/incidencias`: panel de resumen encima del listado (decisión de la usuaria), cada uno con su propia carga y su propio error.
      - `/incidencias/nueva`: formulario.
      - `/incidencias/analizador`: el analizador de CSV, movido con `git mv` sin tocar `IncidentsAnalyzer`.
      - El Sidebar tiene una entrada para cada una.
    - `lib/incidents.ts`: valores del CONTEXT (copia de `incident_model.py`), etiquetas de interfaz, `BRANCH_LABELS` literales, `IncidentApiError`, diccionario de errores por `code` y cliente de los endpoints.
    - `components/incidents/`:
      - `IncidentForm`: obligatorios en cliente, `branch` resaltada con `origin = branch`, `remote` en un `optgroup` aparte, `aria-busy`, errores junto a su campo y confirmación con `role="status"`.
      - `IncidentsStats`: resumen.
      - `IncidentsList`: filtros, estados de carga, error, vacío y vacío por filtros, y cambio de estado optimista con reversión.
      - `IncidentsDashboard`: recarga el resumen tras un cambio de estado.
    - `npm run lint`, `npx tsc --noEmit` y `npm run build` sin errores.
    - Seed ejecutado en la BD de desarrollo (`services/api/data/incidents.json`, 96 incidencias), con autorización de la usuaria.
  - Tests del backend en `services/api/tests/` (`uv run pytest`): 43 tests que pasan, con TinyDB en memoria. `pytest` y `httpx2` como dependencias de desarrollo.
  - **Fallo de concurrencia en TinyDB, corregido** (lo destaparon los tests e2e):
    - `/incidencias` pide el listado y el resumen a la vez. FastAPI ejecuta los endpoints síncronos en un pool de hilos, y `JSONStorage` de TinyDB comparte un único descriptor de archivo: las lecturas simultáneas se movían el cursor y fallaban con `JSONDecodeError` → 500 (23 de 200 peticiones concurrentes). Afectaba también a `auth.json` en la autenticación de cada petición.
    - Arreglo: `LockedJSONStorage` en `app/database.py`, con un lock por archivo en `read`/`write`. Tras el arreglo, 600 de 600 peticiones correctas. El test `tests/test_database.py` lo cubre: sin lock fallan 212 de 400 lecturas.
  - Tests e2e del backoffice con Playwright (`npm run test:e2e`): 16 tests que pasan (1 de setup + 15), estables en ejecuciones repetidas.
    - Usan su propia API (puerto 8100) con BD temporal y seed, y su propio build (`.next/e2e`, puerto 3100).
    - La API gana dos variables opcionales para ello: `NEXOVA_DATA_DIR` y `CORS_ORIGINS`.
    - Capturas en `docs/screenshots/incident-manager/`.

- **Auditoría de gestión de errores, rama `feature/error-handling-audit` (sale de `feature/incident-manager`, PR #10 sin mergear):**
  - Paso 1: informe en `docs/ERROR_HANDLING_AUDIT.md` (commit `1d9c55b`). Cubre backoffice, tracker, `services/api` y scripts: 0 críticos, 6 altos, 23 medios y 26 bajos. Solo lectura; los frontends los revisaron subagentes y se verificaron a mano los hallazgos principales.
  - Paso 2, solo `services/api` (commit `49e322e`):
    - 422 fuera del gestor de incidencias con solo `loc`, `msg` y `type`: nunca `input` (podía devolver la contraseña). El formato `{"detail": [...]}` no cambia, así que el backoffice sigue leyendo los errores por campo.
    - 409 con detail neutro en `POST /users` («No se ha podido crear la cuenta con esos datos») y `PUT /users/{id}` («No se ha podido actualizar el email»). Se mantiene el código 409 por decisión de la usuaria.
    - 404 con detail fijo, sin el id recibido (usuarios, proveedores, incidencias).
    - `app/services/incidents.py` tolera registros corruptos: `/summary` con `.get()`, el listado omite los que no validan (log con solo el id) y una transición desde un estado corrupto da 400 `invalid_transition`.
    - `csv.Error` en `/api/incidents/analyze` → 422 con mensaje legible.
    - Reset de contraseña: `consume_reset_token(token, apply)` aplica el cambio dentro de su lock y marca el token como usado solo si ha ido bien. `create_reset_token` va dentro del try y el log lleva solo el `user_id`.
  - Tests (commits `cd050fb` y `6869967`): `tests/test_users_api.py` y `tests/test_error_handling.py`. `uv run pytest` → 53 tests correctos. Los 7 de `test_error_handling.py` fallan contra el código anterior a los arreglos.
  - Fuera de alcance por decisión de la usuaria: límite de 50 MB leído antes de comprobar el tamaño (M20) y health check de BD corrupta (B21).
  - Paso 3, frontends. Detalle por hallazgo en `docs/ERROR_HANDLING_AUDIT.md`:
    - Backoffice (commit `7437e1c`):
      - Páginas `app/global-error.tsx`, `app/(panel)/error.tsx` y `app/not-found.tsx`.
      - 409 neutro en el registro.
      - Textos fijos por status con `statusErrorMessage` (`lib/api.ts`); suppliers reutiliza el `ApiError` de `lib/account.ts`.
      - Timeout de 15 s en `apiFetch`, parseo JSON protegido, «Reintentar» en el perfil y fechas no válidas como «—».
      - Lint, build y e2e (16 tests) correctos.
    - Tracker (commit `90eab35`, con confirmación de la usuaria para tocar la carpeta protegida):
      - `services/apiClient.ts` (`ApiError`, timeout de 10 s, parseo seguro y comprobación de `NEXT_PUBLIC_API_URL`).
      - Páginas de error y `not-found`.
      - `AuthGuard` ya no cierra la sesión ante red o 5xx: ofrece reintentar.
      - Cargas cancelables con «Reintentar» y estado «Esta candidatura no existe».
      - Lint y build correctos (no tiene tests).
  - Paso 4, scripts (commit `13041b2`):
    - `analyze.py` y `seed_incidents.py` capturan `OSError` y `csv.Error` y salen con código 1.
    - El seed sale con código 1 si descarta todas las filas.
    - `create_admin` comprueba `update_user`.
  - Paso 5: revisión de `console.*`, `print` y `logger.*`: ninguno expone datos sensibles, sin cambios.
  - Fuera de alcance por decisión de la usuaria: JWT en cookie `HttpOnly` (M7/B17), actualizar Next y `pandas_clean.py` (B26). Aplazados por no ser de 1-2 líneas: B6, B7, B9, B16; B1 y B25 en parte; M22 y B24 no se pidieron.
  - Paso 6 (commit `ef0213e`): `GET /api/incidents/{id}` con un registro corrupto da 404 `not_found` y un aviso en el log con solo el id (`get_valid_incident`). `get_incident` sigue devolviendo el documento en bruto porque `change_status` lo necesita para responder 400 `invalid_transition`. `uv run pytest` → 54 tests correctos.

- **Actualizar `next` en `uis/backoffice` (pendiente, en una rama aparte después del merge de `feature/incident-manager`):**
  - El 2026-10-26, `npm audit` marca como **crítico** `next` 16.0.0–16.4.0, que incluye el 16.3.8 del backoffice. Avisos: RCE sin autenticar en la API de optimización de imágenes con SVG, DoS en el App Router con Server Actions y RCE sin autenticar en funciones `use cache` que devuelven typed arrays.
  - Arreglo disponible: `next@16.4.3` (no es un salto de versión mayor). Actualizar también `eslint-config-next` a la misma versión.
  - Decisión de la usuaria: no se actualiza en el PR del gestor de incidencias.
  - Verificar después: `npm run lint`, `npm run build`, `npm run test:e2e` y una revisión manual del login y del panel.
  - Revisar a la vez el tracker (`next@16.3.5`), que está protegido y necesita confirmación.

- **GitHub Pages (sin confirmar si ya se hizo):**
  1. Comprobar que siguen respondiendo:
     - https://caro-it.github.io/company-project-ai-engineering/uis/website/index.html
     - https://caro-it.github.io/company-project-ai-engineering/uis/website/application.html
     - https://caro-it.github.io/company-project-ai-engineering/packages/shared/index.html
  2. Volver a pasar PageSpeed Insights (móvil) y actualizar las cifras del README raíz si cambian.

## Pospuesto

- Nada pospuesto por ahora. `services/api` ya está en marcha (incidencias, proveedores y autenticación).

## Deuda técnica conocida

- `packages/shared/package.json` declara `"main": "index.ts"` y `"types": "index.ts"`, pero **ese `index.ts` no existe** en la raíz del paquete (solo existe `types/index.ts`, que es el placeholder del template). Por eso los tipos se importan por ruta relativa. `packages/shared/` está protegido.
- El devcontainer prepara pnpm y uv; el repo usa npm (ver `techContext.md`).
- Hay archivos de `uis/talent-pipeline-tracker` con BOM UTF-8 (protegido).
- **`uis/talent-pipeline-tracker` usa `next@16.3.5`.** `npm audit` reporta vulnerabilidades críticas (RCE en `next/og`, SSRF en la optimización de imágenes, cache poisoning…) en el rango 16.0.0–16.3.7; se corrigen en 16.3.8. El tracker está protegido, así que actualizarlo requiere confirmación. El backoffice usa 16.3.8, que también es vulnerable desde el aviso del 2026-10-26 (ver "Actualizar `next`" en los próximos pasos).
- `eslint-config-next@16` arrastra `braces` vulnerable (5 avisos *high*, solo en dependencias de desarrollo). `npm audit fix --force` bajaría a `eslint-config-next@14`, así que no se aplica.
- Al pasar Pages a GitHub Actions, la raíz `https://caro-it.github.io/company-project-ai-engineering/` deja de mostrar el README (404). Si se quiere conservar, hay que añadir un `index.html` de redirección en el workflow.
- El README raíz todavía dice que "no existe un `AGENTS.md` en la raíz" (texto del template).
- **AUTH-01:**
  - Un admin puede quitarse su propio rol o desactivarse, y la API puede quedarse sin admin. Se recupera con `create-admin` (documentado en el README de la API).
  - Los JWT no se pueden revocar antes de que caduquen. Desactivar o borrar un usuario sí invalida sus tokens.
  - El `Lock` que garantiza el email único, y el de `LockedJSONStorage`, solo protegen dentro de un proceso. Con varios workers de uvicorn, TinyDB no es seguro: habrá que pasar a una base de datos real.
  - Los tests de `services/api` (pytest) cubren el gestor de incidencias, el seed, la gestión de errores, la autenticación (AUTH-088), proveedores y perfiles (API-042). `GET/PUT/DELETE /users` y los permisos de admin (`require_admin`, `require_self_or_admin`) siguen sin tests propios.
- **AUTH-02:**
  - `isTokenValid()` no verifica la firma del JWT: solo decodifica `exp`. Sirve para no mostrar el panel con un token caducado, pero cualquier token con un `exp` futuro pasa el `AuthGuard`. La validación real la hace la API, y su 401 hace que `apiFetch` cierre la sesión.

- **AUTH-03:**
  - Restablecer o cambiar la contraseña no invalida los JWT ya emitidos: siguen valiendo hasta que caducan.
  - Con el remitente `onboarding@resend.dev`, Resend solo entrega al email de la cuenta de Resend. Para otros destinatarios hace falta verificar un dominio.
  - No hay límite de peticiones en `forgot-password`.
- `uis/backoffice/lib/incidents.ts` copia los valores y `ALLOWED_TRANSITIONS` de `incidents_core/incident_model.py`. Si cambian en Python, hay que cambiarlos a mano en el backoffice.
- Los títulos de pestaña (`metadata`) y todo el backoffice están solo en español; ver la decisión sobre el soporte bilingüe en la fase 3 del gestor.
- **Gestor de incidencias:**
  - `scripts/analyze.py` falla en la consola de Windows (cp1252) al imprimir `├─`. Funciona con `PYTHONIOENCODING=utf-8` o `python -X utf8`. El seed solo imprime ASCII.
  - El seed inserta la incidencia y después su entrada en `incident_seed_log`, sin transacción. Si se corta entre las dos, la siguiente ejecución duplicaría esa incidencia.
  - Ninguna descripción del CSV supera 120 caracteres (la más larga tiene 54), así que el truncado del título no se ejercita con los datos reales.

## Pendiente de confirmar con el mentor

- Inventario: el BRIEFING propone `services/main.py`, `services/models.py`… y el router en `services/routers/inventory.py`; en este monorepo la API vive en `services/api/app/`, así que los archivos están en `services/api/app/` con los mismos nombres.
- Inventario: el BRIEFING no dice si los GET son públicos; se han protegido todos (el backoffice siempre llama con Bearer).

- El responsable de Ventas (Megan Clarke o Marcos Ibáñez); ver `projectbrief.md`.
- Las etiquetas para mostrar de estados, orígenes y categorías del gestor de incidencias; ver `projectbrief.md`.
