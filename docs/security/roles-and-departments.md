# Roles y departamentos

Dos ejes que no se mezclan. El **rol** dice qué puede hacer una persona; el **departamento**, qué datos ve. Cambiar uno no toca el otro.

## Roles

| Rol | Rango | Leer y crear | Actualizar y aprobar | Borrar | Administrar usuarios, roles y departamentos | Ver todos los departamentos |
|---|---|---|---|---|---|---|
| Empleado (`employee`) | 1 | Sí | — | — | — | — |
| Supervisor (`supervisor`) | 2 | Sí | Sí | — | — | — |
| Admin (`admin`) | 3 | Sí | Sí | Sí | Sí | Sí |

## Qué datos son de cada departamento

| Datos | Departamento | Cómo se sabe |
|---|---|---|
| Notas internas (`/internal-reports`) | El que lleva cada nota | `department_id` |
| Incidencias | El de quien la registra; las anteriores, Soporte | `department_id` |
| Proveedores | Recursos Humanos | Todo el directorio: lo pidió y lo mantiene RR. HH. |
| Inventario | Tecnología (equipos y periféricos), RR. HH. (material de oficina), Formación (material formativo) | Por la categoría del activo |
| RFP | Ventas | Todo el módulo |
| Asistente comercial y agente | Cualquiera | El agente solo enseña los tickets y el stock que vería esa persona |

El reparto de proveedores e inventario **no viene en el BRIEFING**: es una propuesta basada en sus documentos de contexto. Se cambia en `services/api/app/access_catalog.py`.

## Cómo se comprueba

Todo pasa por `services/api/app/permissions.py`. Cada ruta declara la capacidad que necesita:

```python
def update_report(..., access: Access = Depends(require(Capability.UPDATE))):  # 403 si el rol no alcanza
    access.ensure_department(report["department_id"])                          # 403 si es de otro departamento
```

Un test recorre los routers y falla si alguno compara roles por su cuenta.

El backoffice oculta lo que no se puede usar (`<Can>` en `components/MeProvider.tsx`), pero quien decide es la API.

## Al actualizar

Los usuarios que ya existían se migran solos al arrancar:

| Antes | Ahora | Departamento |
|---|---|---|
| `admin` | Admin | Tecnología |
| `manager` | Supervisor | **Ninguno** |
| `user` | Empleado | **Ninguno** |

Quien se queda sin departamento no ve datos departamentales hasta que un admin se lo asigne en **Usuarios y permisos**. No se le puede suponer uno.

## Usuarios de prueba

```bash
cd services/api && uv run seed-access   # pide una contraseña común
```

Javier (Selección) y Megan (Ventas) son los dos supervisores de departamentos distintos.
