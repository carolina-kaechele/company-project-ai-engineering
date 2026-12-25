# Registro de auditoría

Responde a tres preguntas sobre cualquier acción sensible: quién, qué y cuándo. Una vez escrito, no se puede cambiar.

## Por qué no se puede cambiar

| Barrera | Contra quién | Dónde |
|---|---|---|
| La aplicación no tiene ninguna función que modifique o borre | Un error o un endpoint nuevo | `app/services/audit.py` |
| Un trigger rechaza `UPDATE`, `DELETE` y `TRUNCATE` | Quien entre en la base de datos | `app/audit_models.py` |
| Cada entrada lleva el hash de la anterior | Quien quite el trigger y toque una fila | `GET /audit/verify` |

**Límite:** si alguien quita el trigger y borra las **últimas** entradas, la cadena sigue cuadrando, porque no queda ninguna posterior que las eche en falta. `verify` devuelve `last_hash`: apuntarlo fuera cada cierto tiempo lo haría detectable.

## Qué se registra

| Del BRIEFING | Acción | Dónde se captura |
|---|---|---|
| Ver o exportar el perfil de un candidato | `candidate.profile_viewed`, `candidate.profile_exported` | `POST /audit/candidate-events` ⚠️ |
| Cambiar el estado de un candidato o reasignarlo | `candidate.status_changed`, `candidate.reassigned` | `POST /audit/candidate-events` ⚠️ |
| Crear o modificar una vacante | `vacancy.created`, `vacancy.updated` | `POST /audit/candidate-events` ⚠️ |
| Cambios en el CRM | `account.status_updated`, `deal.status_updated` | No hay CRM en el monorepo. Se registran las RFP: `rfp_ticket.created` |
| Usuarios, roles y departamentos | `user.*`, `role.*`, `department.*` | Automático |
| Reasignar un ticket de soporte | — | Esa función no existe |

⚠️ **Pendiente de conectar.** Los candidatos que se registran en el portal sí quedan cubiertos: `GET /candidates/{id}` registra cada consulta. Los del tracker están en la API externa de 4Geeks que usa `uis/talent-pipeline-tracker`, así que esta API no ve sus accesos. El endpoint está hecho y probado, pero falta que el tracker lo llame. No se ha tocado porque es una carpeta protegida (`AGENTS.md` §3).

Además: inicios de sesión correctos y fallidos, contraseñas, incidencias, proveedores, inventario, notas internas y lo que hace el agente.

- **Los procesos se distinguen:** `actor_type = process`, con el identificador de la corrida y en nombre de quién actuó.
- **No se guardan** contraseñas, textos de incidencias o notas, ni el email de un login que no existe.
- **Si no se puede registrar, la petición da error 500.** La acción puede haberse hecho ya: auth, incidencias y proveedores están en TinyDB y el registro, en Supabase, sin transacción común.

## Quién lo ve

| Rol | Ve |
|---|---|
| Admin | Todo |
| Supervisor | Su departamento |
| Empleado | Nada (403) |

En el backoffice, **Registro de auditoría**, con filtros por persona, acción, recurso y fechas.

## Datos de ejemplo

```bash
cd services/api && uv run seed-access && uv run seed-audit
```

Son 18 entradas de Selección, Ventas y Tecnología, marcadas con `origin = seed`. Solo se pueden sembrar una vez: el registro no se puede limpiar.
