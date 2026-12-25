"""Emisor OAuth de Nexova para el servidor MCP (mcps/company-tools).

Dos tokens distintos, porque reenviar el del cliente a otra API está prohibido por la
especificación de MCP y le daría más permisos de los que necesita:

1. **Token MCP** (ES256, `aud` = servidor MCP): lo lleva el cliente. Lo verifica el servidor MCP
   con la clave pública de /oauth/jwks. Esta API no lo acepta.
2. **Token de API** (`scope` con lo justo, 1 minuto): el servidor MCP lo pide por cada llamada,
   entregando el anterior (RFC 8693, token exchange). Conserva a la persona, así que se aplican
   su rol y su departamento. Solo abre las rutas de SCOPE_ROUTES.
"""
import hashlib
import re
import secrets
import time
from threading import Lock
from uuid import uuid4

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from jose import JWTError, jwk, jwt
from tinydb import Query

from app.config import settings
from app.database import oauth_clients_table, oauth_keys_table
from app.security import create_access_token
from app.services.users import get_user_by_id, is_candidate

C = Query()
_key_lock = Lock()

TICKETS_READ = "tickets:read"
TICKETS_WRITE = "tickets:write"
INVENTORY_READ = "inventory:read"

_ID = r"[^/]+"
# Lo único que se puede hacer con un token de API de cada scope. No existe un scope para
# escribir en inventario: aunque el servidor MCP lo intentara, esta API respondería 403
SCOPE_ROUTES = {
    TICKETS_READ: [("GET", re.compile(rf"/api/incidents(/{_ID})?"))],
    TICKETS_WRITE: [
        ("POST", re.compile(r"/api/incidents")),
        ("PATCH", re.compile(rf"/api/incidents/{_ID}/status")),
    ],
    INVENTORY_READ: [("GET", re.compile(r"/inventory/products"))],
}
SCOPES = tuple(SCOPE_ROUTES)

MCP_TOKEN_MINUTES = 60
API_TOKEN_MINUTES = 1
# El cliente que es el propio servidor MCP: el único que puede cambiar tokens
EXCHANGE_CLIENT = "nexova-mcp"
# El agente de soporte. No tiene secreto: vive en esta API y firma sus tokens sin pasar por HTTP
AGENT_CLIENT = "nexova-agent"


class OAuthError(Exception):
    """Error con los códigos de RFC 6749 §5.2."""

    def __init__(self, code: str, description: str, status: int = 400):
        super().__init__(description)
        self.code = code
        self.description = description
        self.status = status


# --- Clave de firma --------------------------------------------------------------------


def _signing_key() -> dict:
    """{"kid", "pem"}. Se crea la primera vez y se guarda con los usuarios (data/auth.json)."""
    with _key_lock:
        if stored := oauth_keys_table.all():
            return dict(stored[-1])
        pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ).decode()
        key = {"kid": uuid4().hex, "pem": pem}
        oauth_keys_table.insert(key)
        return key


def public_keys() -> dict:
    """JWKS: solo la parte pública."""
    key = _signing_key()
    public = jwk.construct(key["pem"], "ES256").public_key().to_dict()
    return {"keys": [{**public, "kid": key["kid"], "use": "sig", "alg": "ES256"}]}


# --- Clientes ----------------------------------------------------------------------------


def _hash(secret: str) -> str:
    # sha256 basta: el secreto es aleatorio de 256 bits, no una contraseña que se pueda adivinar
    return hashlib.sha256(secret.encode()).hexdigest()


def save_client(client_id: str, scopes: list[str], user_id: str | None) -> str:
    """Crea el cliente o le cambia el secreto. Devuelve el secreto: no se vuelve a mostrar.

    `user_id`: la cuenta con la que actúa. Tiene su rol y su departamento, ni uno más."""
    secret = secrets.token_urlsafe(32)
    oauth_clients_table.upsert(
        {"client_id": client_id, "secret_hash": _hash(secret), "scopes": scopes, "user_id": user_id},
        C.client_id == client_id,
    )
    return secret


def authenticate_client(client_id: str, secret: str) -> dict:
    client = oauth_clients_table.get(C.client_id == client_id)
    expected = client["secret_hash"] if client else _hash("")
    if not secrets.compare_digest(_hash(secret), expected) or client is None:
        raise OAuthError("invalid_client", "Cliente o secreto incorrectos", 401)
    return dict(client)


def _narrow(requested: str | None, allowed: list[str]) -> list[str]:
    """Los scopes pedidos, o todos los permitidos si no se pide ninguno. Nunca más."""
    scopes = requested.split() if requested else list(allowed)
    if not scopes or not set(scopes) <= set(allowed):
        raise OAuthError("invalid_scope", f"Scopes permitidos: {' '.join(allowed)}")
    return scopes


def _active_staff(user_id: str | None) -> dict:
    user = get_user_by_id(user_id) if user_id else None
    if user is None or not user["is_active"] or is_candidate(user):
        raise OAuthError("invalid_grant", "La cuenta de este cliente no existe o está desactivada")
    return user


# --- Tokens --------------------------------------------------------------------------------


def _response(token: str, minutes: int, scopes: list[str]) -> dict:
    return {
        "access_token": token, "token_type": "Bearer", "expires_in": minutes * 60, "scope": " ".join(scopes),
    }


def mcp_token(user: dict, client_id: str, scopes: list[str], minutes: int = MCP_TOKEN_MINUTES) -> str:
    key = _signing_key()
    now = int(time.time())
    claims = {
        "iss": settings.OAUTH_ISSUER, "aud": settings.MCP_RESOURCE, "sub": user["id"],
        "client_id": client_id, "scope": " ".join(scopes), "iat": now, "exp": now + minutes * 60,
        "jti": uuid4().hex, "ver": user.get("token_version", 0),
    }
    return jwt.encode(claims, key["pem"], algorithm="ES256", headers={"kid": key["kid"]})


def client_credentials(client: dict, scope: str | None, resource: str | None) -> dict:
    if resource and resource != settings.MCP_RESOURCE:
        raise OAuthError("invalid_target", "Este emisor solo da tokens para el servidor MCP")
    if client["client_id"] == EXCHANGE_CLIENT:
        raise OAuthError("unauthorized_client", "Este cliente solo puede cambiar tokens")
    scopes = _narrow(scope, client["scopes"])
    token = mcp_token(_active_staff(client["user_id"]), client["client_id"], scopes)
    return _response(token, MCP_TOKEN_MINUTES, scopes)


def exchange(client: dict, subject_token: str, scope: str | None) -> dict:
    if client["client_id"] != EXCHANGE_CLIENT:
        raise OAuthError("unauthorized_client", "Este cliente no puede cambiar tokens")
    try:
        claims = jwt.decode(
            subject_token, jwk.construct(_signing_key()["pem"], "ES256").public_key().to_dict(),
            algorithms=["ES256"], audience=settings.MCP_RESOURCE, issuer=settings.OAUTH_ISSUER,
            options={"require_exp": True},
        )
    except JWTError:
        raise OAuthError("invalid_grant", "El token no es válido o ha caducado") from None
    user = _active_staff(claims["sub"])
    if claims.get("ver", 0) != user.get("token_version", 0):
        raise OAuthError("invalid_grant", "La cuenta ha cambiado de contraseña: pide otro token")
    scopes = _narrow(scope, claims["scope"].split())
    token = create_access_token(
        user, minutes=API_TOKEN_MINUTES, scope=" ".join(scopes), client_id=claims["client_id"]
    )
    return _response(token, API_TOKEN_MINUTES, scopes)


def scope_allows(scope: str, method: str, path: str) -> bool:
    return any(
        method == allowed and pattern.fullmatch(path)
        for name in scope.split() for allowed, pattern in SCOPE_ROUTES.get(name, ())
    )
