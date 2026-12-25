# Servidor MCP de Nexova

Expone los tickets y el inventario a cualquier cliente MCP autorizado. El agente de soporte es uno de ellos.

| Tool | Qué hace | Scope |
|---|---|---|
| `tickets_search` | Estado de un ticket, o listado con filtros | `tickets:read` |
| `tickets_create` | Crea un ticket | `tickets:write` |
| `tickets_update_status` | Cambia el estado (`PATCH /api/incidents/{id}/status`) | `tickets:write` |
| `inventory_query` | Consulta existencias. **Solo lectura** | `inventory:read` |

**Stack:** Python, [FastMCP](https://gofastmcp.com), [MCP Auth](https://mcp-auth.dev). **Puerto:** 8010.

## Ponerlo en marcha

Con la API funcionando (`services/api`, puerto 8000):

```bash
cd services/api
uv run setup-mcp tu@email.com        # crea el .env de este servidor y te da un token de 60 min

cd ../../mcps/company-tools
uv run nexova-mcp                    # http://localhost:8010/mcp
uv run python check.py <token>       # en otra terminal: prueba todas las tools
```

`check.py` crea un ticket de prueba y lo deja descartado.

## Probarlo en MCP Playground

Desde GitHub Codespaces, porque Playground no llega a tu `localhost`:

1. Arranca la API y este servidor como arriba.
2. En la pestaña **Ports**, añade el **8010** y ponlo en **Public**. Solo ese: el 8000 no.
3. Copia su dirección y añade `/mcp`: `https://<nombre>-8010.app.github.dev/mcp`
4. En [MCP Playground](https://www.mcpplayground.tech/playground), pega esa URL y, como Bearer token, el que te dio `setup-mcp`.
5. Prueba cada tool. En `inventory_query`, pon `operation` = `update` para ver el rechazo.
6. Al terminar, vuelve a poner el puerto en **Private**.

## Cómo se protege

```mermaid
sequenceDiagram
  participant C as Cliente
  participant A as API de Nexova (emisor)
  participant M as Servidor MCP
  C->>A: POST /oauth/token (client_credentials)
  A-->>C: token MCP, 60 min
  C->>M: tools/call + token MCP
  M->>M: firma, emisor, destinatario, caducidad y scope
  M->>A: cambia el token por uno de 1 min con un solo scope
  M->>A: llamada a la API en nombre de la persona
  A-->>M: datos, según su rol y su departamento
  M-->>C: resultado
```

- **Sin token no hay nada**, ni listar tools.
- **El token del cliente no se reenvía.** La especificación de MCP lo prohíbe: se cambia por otro con lo justo ([RFC 8693](https://www.rfc-editor.org/rfc/rfc8693)).
- **El inventario es de solo lectura por tres vías:** no existe un scope de escritura, `inventory_query` rechaza cualquier `operation` que no sea `read` y la API responde 403 a ese token en cualquier otra ruta.
- **Cada cliente actúa como una persona.** Si se desactiva su cuenta, deja de funcionar.
- **Título y descripción no salen:** son texto libre de clientes.

## Decisiones

- **Streamable HTTP, no stdio.** Lo usan varios clientes, también remotos. Con stdio cada uno arrancaría su copia y no habría a quién pedirle el token.
- **Sin sesiones.** Cada petición trae su token, así que ninguna hereda los permisos de otra.
- **La API es el emisor OAuth.** Ya tiene las cuentas y evita contratar un servicio. Solo atiende a programas (`client_credentials`): no hay pantalla para que una persona dé permiso.
- **`mcpauth` 0.2.0b1**, una beta: la última estable no publica el Protected Resource Metadata que exige MCP.

## Errores

| Dónde | Código | Cuándo |
|---|---|---|
| **Autenticación** · HTTP 401 | `missing_auth_header`, `invalid_token`, `invalid_issuer`, `invalid_audience` | Falta el token, no es válido, ha caducado o es para otro servicio |
| **Autorización** · resultado con `isError` | `insufficient_scope` | Al token le falta el scope |
| | `forbidden` | Es de otro departamento, o no lo permiten el rol o la cuenta |
| | `inventory_read_only` | Intento de modificar el inventario |
| **Validación** · resultado con `isError` | `validation_error` | Falta un argumento o su valor no vale |
| | `not_found`, `invalid_transition`, `confirmation_required` | El ticket no existe, no puede pasar a ese estado, o cerrarlo necesita que alguien lo confirme |
| **Servicio** · resultado con `isError` | `rate_limited`, `upstream_unavailable` | Demasiadas peticiones, o la API no responde |

Los de `isError` son un JSON: `{"code": "...", "message": "..."}`.

## Registro

Una línea por llamada, sin los argumentos porque pueden llevar datos personales:

```json
{"client": "mcp-playground", "user": "0adf…", "tool": "inventory_query", "result": "inventory_read_only", "ms": 1}
```

Lo que cambia un ticket queda además en el registro de auditoría, con el origen `mcp:<cliente>`.

## Tests

En `services/api/tests/test_mcp.py`: arrancan este servidor contra la API de verdad.

```bash
cd services/api && uv run pytest tests/test_mcp.py -v
```
