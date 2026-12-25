"""Cliente de LinkedIn (OAuth 2.0 / OpenID Connect).

Solo se usa para saber quién es la persona: se cambia el código por un token de acceso, se
pide su identidad y el token se descarta. No se guarda ni se escribe en los logs.
"""
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

from app.config import settings

TIMEOUT_SECONDS = 10.0


class LinkedInNotConfigured(Exception):
    """Faltan LINKEDIN_CLIENT_ID o LINKEDIN_CLIENT_SECRET."""


class LinkedInError(Exception):
    """LinkedIn no ha confirmado la identidad."""


@dataclass(frozen=True)
class Identity:
    provider_user_id: str
    email: str


def authorization_url(state: str) -> str:
    if not (settings.LINKEDIN_CLIENT_ID and settings.LINKEDIN_CLIENT_SECRET):
        raise LinkedInNotConfigured
    return f"{settings.LINKEDIN_AUTHORIZATION_URL}?" + urlencode({
        "response_type": "code",
        "client_id": settings.LINKEDIN_CLIENT_ID,
        "redirect_uri": settings.OAUTH_REDIRECT_URI,
        "state": state,
        "scope": "openid profile email",
    })


def fetch_identity(code: str) -> Identity:
    try:
        with httpx.Client(timeout=TIMEOUT_SECONDS) as client:
            token = client.post(settings.LINKEDIN_TOKEN_URL, data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": settings.LINKEDIN_CLIENT_ID,
                "client_secret": settings.LINKEDIN_CLIENT_SECRET,
                "redirect_uri": settings.OAUTH_REDIRECT_URI,
            })
            token.raise_for_status()
            info = client.get(
                settings.LINKEDIN_USERINFO_URL,
                headers={"Authorization": f"Bearer {token.json()['access_token']}"},
            )
            info.raise_for_status()
            data = info.json()
        subject = data["sub"]
        if not isinstance(subject, str) or not subject:
            raise ValueError("sub vacío")
        return Identity(provider_user_id=subject, email=str(data.get("email") or ""))
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        # Solo el tipo: el mensaje de httpx puede llevar la URL con datos
        raise LinkedInError(type(error).__name__) from None
