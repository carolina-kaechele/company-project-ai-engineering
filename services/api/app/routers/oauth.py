"""Emisor OAuth del servidor MCP: metadatos, claves públicas y tokens."""
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from app.config import settings
from app.deps import origin_of, too_many_requests
from app.services import oauth
from app.services.rate_limit import client_limiter

router = APIRouter(tags=["oauth"])
_basic = HTTPBasic(auto_error=False)

TOKEN_EXCHANGE = "urn:ietf:params:oauth:grant-type:token-exchange"
NO_STORE = {"Cache-Control": "no-store"}


@router.get("/.well-known/oauth-authorization-server")
def metadata() -> dict:
    """RFC 8414. Sin authorization_endpoint: aquí no entran personas, solo programas."""
    issuer = settings.OAUTH_ISSUER
    return {
        "issuer": issuer,
        "token_endpoint": f"{issuer}/oauth/token",
        "jwks_uri": f"{issuer}/oauth/jwks",
        "scopes_supported": list(oauth.SCOPES),
        "response_types_supported": [],
        "grant_types_supported": ["client_credentials", TOKEN_EXCHANGE],
        "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"],
    }


@router.get("/oauth/jwks")
def jwks() -> dict:
    return oauth.public_keys()


@router.post("/oauth/token")
def token(
    request: Request,
    grant_type: Annotated[str, Form()],
    client_id: Annotated[str | None, Form()] = None,
    client_secret: Annotated[str | None, Form()] = None,
    scope: Annotated[str | None, Form()] = None,
    resource: Annotated[str | None, Form()] = None,
    subject_token: Annotated[str | None, Form()] = None,
    basic: HTTPBasicCredentials | None = Depends(_basic),
) -> JSONResponse:
    name, secret = (basic.username, basic.password) if basic else (client_id or "", client_secret or "")
    with too_many_requests():
        client_limiter.check(origin_of(request), name)
    try:
        client = oauth.authenticate_client(name, secret)
        client_limiter.forgive(origin_of(request), name)
        if grant_type == "client_credentials":
            body = oauth.client_credentials(client, scope, resource)
        elif grant_type == TOKEN_EXCHANGE:
            body = oauth.exchange(client, subject_token or "", scope)
        else:
            raise oauth.OAuthError("unsupported_grant_type", "Usa client_credentials")
    except oauth.OAuthError as error:
        return JSONResponse(
            {"error": error.code, "error_description": error.description}, error.status, NO_STORE
        )
    return JSONResponse(body, headers=NO_STORE)
