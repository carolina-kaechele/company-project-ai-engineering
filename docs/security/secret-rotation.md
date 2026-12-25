# Rotar un secreto

Cuándo: cada 6 meses, cuando se va alguien que lo conocía y **de inmediato** si se ha filtrado.

Los secretos están en `services/api/.env`, nunca en git. La API los lee al arrancar: cada cambio necesita reiniciarla, unos segundos. Hazlo fuera de horas de trabajo.

## `SECRET_KEY`, sin cerrar sesiones

Firma las sesiones. Durante la rotación valen las dos claves, pero solo firma la nueva.

1. Genera la nueva: `openssl rand -hex 32`
2. En `.env`, pasa la actual a `SECRET_KEY_PREVIOUS` y pon la nueva en `SECRET_KEY`.
3. Reinicia la API. Las sesiones abiertas siguen funcionando.
4. Espera 30 minutos (`ACCESS_TOKEN_EXPIRE_MINUTES`): ya habrán caducado todas las firmadas con la antigua.
5. Vacía `SECRET_KEY_PREVIOUS` y reinicia. La antigua ya no sirve.

**Si se ha filtrado, no uses `SECRET_KEY_PREVIOUS`:** quien la tenga seguiría firmando sesiones. Cambia solo `SECRET_KEY` y reinicia; todos tendrán que volver a entrar.

Comprobado en `test_rotar_la_clave_no_cierra_las_sesiones_abiertas` y `test_sin_clave_anterior_solo_vale_la_actual`.

## Los demás

El orden es siempre el mismo: **crear la nueva → ponerla → reiniciar → comprobar → borrar la antigua**. Nunca borres primero.

| Secreto | Dónde se crea | Comprobar |
|---|---|---|
| `GEEKS_LLM_API_KEY` | 4Geeks: Perfil → Resources → LLM API Keys | Una pregunta en Conocimiento |
| `RESEND_API_KEY` | resend.com/api-keys | Pide un enlace de recuperación para tu cuenta |
| `LINKEDIN_CLIENT_SECRET` | LinkedIn Developers, en tu app | Entra con LinkedIn |
| `DATABASE_URL` | Supabase | Abre Inventario |

- **`DATABASE_URL`:** cambiar la contraseña en Supabase anula la antigua al momento, y la API pierde la base de datos hasta que reinicie con la nueva. Para evitarlo, crea otro usuario de PostgreSQL con los mismos permisos, cambia la URL y borra el anterior al final.
- **`LINKEDIN_CLIENT_SECRET`:** si LinkedIn no te deja tener dos a la vez, ese botón fallará hasta que reinicies. Entrar con contraseña sigue funcionando.

## Si un secreto llega a git

Rótalo ya. Borrarlo en otro commit no sirve: sigue en el historial y puede que alguien lo haya copiado.
