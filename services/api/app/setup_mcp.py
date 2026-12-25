"""Prepara el servidor MCP: crea sus clientes OAuth y su .env.

Uso (desde services/api):  uv run setup-mcp tu@email.com

- `nexova-mcp`: el propio servidor. Su secreto se escribe en mcps/company-tools/.env
- `mcp-playground`: para probar desde un cliente externo. Actúa con la cuenta que indiques, así
  que verá lo que vea esa persona. Imprime un token de 60 minutos, no su secreto.

Se puede repetir: cambia los secretos y da un token nuevo.
"""
import sys
from pathlib import Path

from app.config import settings
from app.services import oauth
from app.services.users import get_user_by_email, is_candidate

MCP_DIR = Path(__file__).resolve().parents[3] / "mcps" / "company-tools"
PLAYGROUND_CLIENT = "mcp-playground"


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Uso: uv run setup-mcp tu@email.com")
    user = get_user_by_email(sys.argv[1])
    if user is None or is_candidate(user):
        sys.exit("No hay ninguna cuenta del backoffice con ese email")

    secret = oauth.save_client(oauth.EXCHANGE_CLIENT, [], None)
    env = MCP_DIR / ".env"
    env.write_text(
        f"NEXOVA_API_URL={settings.OAUTH_ISSUER}\nMCP_RESOURCE={settings.MCP_RESOURCE}\n"
        f"MCP_CLIENT_SECRET={secret}\n",
        encoding="utf-8", newline="\n",
    )
    env.chmod(0o600)
    oauth.save_client(PLAYGROUND_CLIENT, list(oauth.SCOPES), user["id"])
    print("Listo: mcps/company-tools/.env creado. Reinicia el servidor MCP si estaba en marcha.\n")
    print("Token para probar (60 minutos). No lo compartas: actúa con tu cuenta.\n")
    print(oauth.mcp_token(user, PLAYGROUND_CLIENT, list(oauth.SCOPES)))


if __name__ == "__main__":
    main()
