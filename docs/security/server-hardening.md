# Endurecimiento del servidor

Para el VPS del ticket #infra-40 (Ubuntu 22.04). Lo hace [`infra/harden-vps.sh`](../../infra/harden-vps.sh).

> **Pendiente de ejecutar.** El script está revisado con `shellcheck`, pero no se ha lanzado en el VPS. La evidencia del "después" se obtiene con `harden-vps.sh check` (paso 4).

## Línea base

Del diagnóstico y el despliegue de noviembre (`docs/docker/` en la rama `feature/docker-monorepo`, PR #17):

| Qué | Antes | Riesgo | Después |
|---|---|---|---|
| Acceso SSH | Directo como `root` | Una clave robada da el control total, sin rastro de quién entró | `PermitRootLogin no`, solo con clave |
| Usuario operativo | No hay | Todo se hace como root | `nexova-ops`, con `sudo` |
| Firewall | `ufw` inactivo hasta el despliegue; después, 22, 3000, 3001 y 8000 | Los tres últimos van sin cifrar: las contraseñas viajan a la vista | Solo 22 |
| Docker | Publica en `0.0.0.0` y se salta `ufw` | Cerrar un puerto en `ufw` no lo cierra | Cadena `DOCKER-USER` |
| Claves (`.env`) | En la carpeta del código | Se copian o se leen con el código | `/etc/nexova/nexova.env`, `640 root:nexova-ops` |
| Logs | Sin carpeta propia | — | `/var/log/nexova`, `750` |

## Pasos

Ten a mano la consola web de DigitalOcean (Droplet → Access), por si te quedas fuera.

1. **Desde tu PC**, copia el script y prepara el servidor. `root` sigue entrando:

   ```bash
   scp infra/harden-vps.sh bc-vps-317:/root/
   ssh bc-vps-317 "bash /root/harden-vps.sh check > /root/hardening-antes.txt 2>&1; bash /root/harden-vps.sh prepare"
   ```

2. **En otra terminal**, comprueba que entras con el usuario nuevo. Si esto falla, no sigas:

   ```bash
   ssh nexova-ops@<IP_VPS> sudo -v
   ```

3. **Cierra root.** El script se niega si `nexova-ops` no ha entrado antes:

   ```bash
   ssh nexova-ops@<IP_VPS> sudo bash /root/harden-vps.sh lock
   ```

   Después, en `~/.ssh/config`, cambia `User root` por `User nexova-ops` en `bc-vps-317`.

4. **Guarda la evidencia:**

   ```bash
   ssh nexova-ops@<IP_VPS> sudo bash /root/harden-vps.sh check > docs/security/evidence/hardening-despues.txt
   ssh root@<IP_VPS>      # tiene que responder: Permission denied (publickey)
   ```

   Antes de subirla, quita la IP pública si aparece.

## Usar la aplicación con los puertos cerrados

Hasta que haya un dominio con HTTPS, por un túnel cifrado:

```bash
ssh -N -L 3001:localhost:3001 -L 8000:localhost:8000 nexova-ops@<IP_VPS>
```

El backoffice queda en `http://localhost:3001`. En el `.env` del servidor, `NEXT_PUBLIC_API_URL` y `CORS_ORIGINS` tienen que usar `localhost`.

Con un proxy con TLS delante: `PUBLIC_PORTS="80 443" bash harden-vps.sh prepare`.

## Lo que no cubre

- **OpenClaw sigue como root.** Su servicio y su carpeta son de `root`; cambiarlo es otro trabajo y no afecta a Nexova. Solo escucha en localhost.
- **Los contenedores corren como root y en modo desarrollo** (`--reload`). Se arregla en los Dockerfile, que están en el PR #17.
