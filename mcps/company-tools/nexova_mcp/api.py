"""Cliente de la API de Nexova. Es el único camino a los datos: aquí no se abre ninguna BD.

El token del cliente no se reenvía: por cada llamada se cambia por uno de 1 minuto con el
único scope que hace falta (RFC 8693). La API aplica el rol y el departamento de la persona.
"""
from typing import Any

import httpx

from nexova_mcp.auth import issuer, require_scope
from nexova_mcp.config import settings
from nexova_mcp.errors import CodedError

_http = httpx.AsyncClient(base_url=settings.NEXOVA_API_URL, timeout=3.0)


async def _send(method: str, url: str, **kwargs: Any) -> httpx.Response:
    try:
        response = await _http.request(method, url, **kwargs)
    except httpx.HTTPError:
        raise CodedError("upstream_unavailable") from None
    if response.status_code == 429:
        raise CodedError("rate_limited", f"Espera {response.headers.get('retry-after', '60')} s")
    if response.status_code >= 500:
        raise CodedError("upstream_unavailable")
    return response


async def request(scope: str, method: str, path: str, **kwargs: Any) -> httpx.Response:
    info = require_scope(scope)
    exchanged = await _send(
        "POST", issuer.metadata.token_endpoint, auth=("nexova-mcp", settings.MCP_CLIENT_SECRET),
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
            "subject_token": info.token, "scope": scope,
            "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
        },
    )
    if exchanged.status_code == 401:
        raise CodedError("upstream_unavailable", "Este servidor tiene mal su secreto: ejecuta setup-mcp")
    if exchanged.is_error:  # la cuenta se ha desactivado o ha cambiado de contraseña
        raise CodedError("forbidden", exchanged.json()["error_description"])

    headers = {"Authorization": f"Bearer {exchanged.json()['access_token']}"}
    response = await _send(method, path, headers=headers, **kwargs)
    if response.is_success:
        return response

    body = response.json()
    message = body.get("detail")
    if response.status_code == 403:
        raise CodedError("forbidden", message)
    if response.status_code == 404:
        raise CodedError("not_found", message)
    if body.get("code") in ("invalid_transition", "confirmation_required"):
        raise CodedError(body["code"], message)
    fields = "; ".join(error["message"] for error in body.get("errors", []))
    raise CodedError("validation_error", fields or None)
