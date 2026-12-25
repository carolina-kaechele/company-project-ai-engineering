#!/usr/bin/env bash
# Endurecimiento del VPS (Ubuntu 22.04): usuario operativo, SSH, permisos y firewall.
#
# Va en dos pasos para no quedarse fuera. Entre uno y otro hay que comprobar, desde otra
# terminal, que se entra con el usuario nuevo:
#
#   bash harden-vps.sh prepare   # usuario, carpetas y firewall. root sigue entrando por SSH
#   ssh nexova-ops@<IP> sudo -v  # desde tu PC, en OTRA terminal: tiene que funcionar
#   bash harden-vps.sh lock      # cierra el acceso SSH de root y las contraseñas
#   bash harden-vps.sh check     # solo lee: estado actual, para guardarlo como evidencia
#
# Variables opcionales:
#   OPS_USER=nexova-ops
#   APP_DIR=/root/company-project-ai-engineering   repo desplegado por deploy-vps.sh
#   PUBLIC_PORTS=""     puertos abiertos además del 22. Con TLS delante: "80 443".
#                       Sin TLS se deja vacío: 3000, 3001 y 8000 van sin cifrar y por ahí
#                       viajan contraseñas. Se usan con un túnel SSH (ver docs/security).
#
# Guía: docs/security/server-hardening.md
set -euo pipefail

OPS_USER="${OPS_USER:-nexova-ops}"
APP_DIR="${APP_DIR:-/root/company-project-ai-engineering}"
PUBLIC_PORTS="${PUBLIC_PORTS:-}"
SSHD_CONF=/etc/ssh/sshd_config.d/00-nexova.conf
CONFIG_DIR=/etc/nexova
LOG_DIR=/var/log/nexova

log() { printf '\n==> %s\n' "$*"; }
fail() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

require_root() { [ "$(id -u)" -eq 0 ] || fail "ejecútalo como root o con sudo."; }

prepare() {
  require_root
  log "Usuario operativo $OPS_USER"
  if ! id "$OPS_USER" >/dev/null 2>&1; then
    adduser --disabled-password --gecos "" "$OPS_USER"
  fi
  usermod -aG sudo "$OPS_USER"
  [ -s /root/.ssh/authorized_keys ] || fail "root no tiene claves en authorized_keys: no hay ninguna que copiar."
  install -d -m 700 -o "$OPS_USER" -g "$OPS_USER" "/home/$OPS_USER/.ssh"
  install -m 600 -o "$OPS_USER" -g "$OPS_USER" /root/.ssh/authorized_keys "/home/$OPS_USER/.ssh/authorized_keys"
  # Entra solo con clave SSH y no tiene contraseña: sudo no puede pedirle una
  echo "$OPS_USER ALL=(ALL) NOPASSWD:ALL" > "/etc/sudoers.d/$OPS_USER"
  chmod 440 "/etc/sudoers.d/$OPS_USER"
  visudo -cf "/etc/sudoers.d/$OPS_USER"

  log "Carpetas: configuración, logs y código"
  install -d -m 750 -o root -g "$OPS_USER" "$CONFIG_DIR"
  install -d -m 750 -o "$OPS_USER" -g adm "$LOG_DIR"
  if [ -f "$APP_DIR/.env" ] && [ ! -L "$APP_DIR/.env" ]; then
    # Las claves salen de la carpeta del código. docker compose las lee por el enlace
    install -m 640 -o root -g "$OPS_USER" "$APP_DIR/.env" "$CONFIG_DIR/nexova.env"
    rm "$APP_DIR/.env"
    ln -s "$CONFIG_DIR/nexova.env" "$APP_DIR/.env"
  fi
  [ ! -d "$APP_DIR" ] || chmod -R o-rwx "$APP_DIR"

  log "Firewall (ufw)"
  command -v ufw >/dev/null 2>&1 || { apt-get update; apt-get install -y ufw; }
  ufw default deny incoming
  ufw default allow outgoing
  ufw allow OpenSSH   # siempre antes de activar
  for port in 3000 3001 8000; do ufw --force delete allow "$port/tcp" >/dev/null 2>&1 || true; done
  for port in $PUBLIC_PORTS; do ufw allow "$port/tcp"; done
  ufw --force enable

  docker_firewall
  log "Listo. Ahora, desde OTRA terminal de tu PC:  ssh $OPS_USER@<IP> sudo -v"
  echo "Si funciona:  bash $0 lock"
}

# Docker escribe sus reglas por delante de ufw: un puerto publicado queda abierto aunque ufw
# lo cierre. DOCKER-USER es la cadena que Docker reserva para filtrar antes que las suyas.
docker_firewall() {
  if ! command -v docker >/dev/null 2>&1; then echo "Docker no está instalado: nada que filtrar."; return; fi
  log "Firewall de los contenedores (DOCKER-USER)"
  local interface
  interface="$(ip route show default | awk '{print $5; exit}')"
  [ -n "$interface" ] || fail "no se encuentra la interfaz de red pública."
  cat > /usr/local/sbin/nexova-docker-firewall <<EOF
#!/usr/bin/env bash
# Generado por infra/harden-vps.sh. Se ejecuta en cada arranque, después de Docker.
set -euo pipefail
for ipt in iptables ip6tables; do
  \$ipt -L DOCKER-USER -n >/dev/null 2>&1 || continue
  \$ipt -F DOCKER-USER
  \$ipt -A DOCKER-USER -i $interface -m conntrack --ctstate RELATED,ESTABLISHED -j RETURN
  for port in $PUBLIC_PORTS; do
    \$ipt -A DOCKER-USER -i $interface -p tcp -m conntrack --ctorigdstport \$port -j RETURN
  done
  \$ipt -A DOCKER-USER -i $interface -j DROP
  \$ipt -A DOCKER-USER -j RETURN
done
EOF
  chmod 700 /usr/local/sbin/nexova-docker-firewall
  cat > /etc/systemd/system/nexova-docker-firewall.service <<'EOF'
[Unit]
Description=Cierra los puertos de Docker que no son públicos
After=docker.service
Requires=docker.service
PartOf=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/nexova-docker-firewall

[Install]
WantedBy=docker.service
EOF
  systemctl daemon-reload
  systemctl enable nexova-docker-firewall.service
  systemctl restart nexova-docker-firewall.service
}

lock() {
  require_root
  # Solo se cierra root si el usuario nuevo ha entrado ya por SSH alguna vez
  if ! grep -q "^$OPS_USER .*[0-9a-f][.:]" <<<"$(last -w "$OPS_USER" 2>/dev/null)"; then
    fail "$OPS_USER todavía no ha entrado por SSH. Prueba antes, desde otra terminal: ssh $OPS_USER@<IP>"
  fi
  log "SSH: sin root y sin contraseñas"
  cat > "$SSHD_CONF" <<EOF
# Generado por infra/harden-vps.sh. Para deshacerlo: borrar este archivo y reiniciar ssh
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
MaxAuthTries 3
X11Forwarding no
EOF
  if ! sshd -t; then
    rm "$SSHD_CONF"
    fail "la configuración de sshd no es válida. No se ha cambiado nada."
  fi
  systemctl reload ssh
  log "Hecho. No cierres esta sesión hasta entrar otra vez como $OPS_USER."
}

check() {
  require_root
  log "SSH"
  sshd -T | grep -E '^(permitrootlogin|passwordauthentication|kbdinteractiveauthentication|maxauthtries) '
  log "Usuario operativo"
  id "$OPS_USER" || true
  log "Permisos"
  stat -c '%A %U:%G %n' "$CONFIG_DIR" "$CONFIG_DIR"/* "$LOG_DIR" "$APP_DIR" 2>/dev/null || true
  log "Firewall"
  ufw status verbose
  iptables -S DOCKER-USER 2>/dev/null || echo "Sin cadena DOCKER-USER"
  log "Puertos que escuchan fuera de localhost"
  ss -tlnH | awk '{print $4}' | grep -vE '^(127\.|\[::1\])' | sort -u
}

case "${1:-}" in
  prepare | lock | check) "$1" ;;
  *) sed -n '2,20p' "$0"; exit 1 ;;
esac
