"""OAuth con MCP Auth (https://mcp-auth.dev): este servidor es un *resource server*.

- Publica el Protected Resource Metadata (RFC 9728): dónde pedir un token y qué scopes hay.
- Valida la firma, el emisor, la caducidad y el destinatario (`aud`) de cada petición, también
  las de listar tools. Sin un token válido: 401.
- El scope de cada tool lo comprueba require_scope(). Sin él: insufficient_scope.

No se usa la autenticación propia de FastMCP.
"""
import time
from functools import cache

from jwt import PyJWKClient
from mcpauth import MCPAuth
from mcpauth.config import AuthServerType
from mcpauth.exceptions import BearerAuthExceptionCode, MCPAuthBearerAuthException, MCPAuthConfigException
from mcpauth.types import AuthInfo, ResourceServerConfig, ResourceServerMetadata
from mcpauth.utils import create_verify_jwt, fetch_server_config

from nexova_mcp.config import settings
from nexova_mcp.errors import CodedError

SCOPES = {
    "tickets:read": "Consultar tickets",
    "tickets:write": "Crear tickets y cambiar su estado",
    "inventory:read": "Consultar el inventario. No existe un scope para modificarlo",
}


def _discover(attempts: int = 30):
    """Metadatos del emisor. La API puede estar arrancando a la vez que este servidor."""
    for attempt in range(attempts):
        try:
            return fetch_server_config(
                settings.NEXOVA_API_URL, type=AuthServerType.OAUTH,
                # mcpauth exige este campo aunque el emisor solo atienda a programas. Es para
                # construir su modelo: ni se usa ni se publica
                transpile_data=lambda data: {"authorization_endpoint": data["issuer"], **data},
            )
        except MCPAuthConfigException:
            if attempt == attempts - 1:
                raise
            time.sleep(1)


issuer = _discover()
mcp_auth = MCPAuth(protected_resources=ResourceServerConfig(metadata=ResourceServerMetadata(
    resource=settings.MCP_RESOURCE,
    resource_name="Nexova: tickets e inventario",
    authorization_servers=[issuer],
    scopes_supported=list(SCOPES),
    bearer_methods_supported=["header"],
)))


@cache
def _verify_jwt():
    # Un solo PyJWKClient: guarda las claves públicas, en vez de pedirlas en cada petición
    return create_verify_jwt(PyJWKClient(issuer.metadata.jwks_uri), algorithms=["ES256"], leeway=5)


def verify(token: str) -> AuthInfo:
    info = _verify_jwt()(token)
    if info.issuer != issuer.metadata.issuer:
        raise MCPAuthBearerAuthException(BearerAuthExceptionCode.INVALID_ISSUER)
    return info


bearer_auth = mcp_auth.bearer_auth_middleware(
    verify, audience=settings.MCP_RESOURCE, resource=settings.MCP_RESOURCE
)


def require_scope(scope: str) -> AuthInfo:
    info = mcp_auth.auth_info
    if info is None or scope not in info.scopes:
        raise CodedError("insufficient_scope", f"Esta tool necesita el scope {scope}")
    return info
