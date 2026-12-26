"""Configuración de la API leída de services/api/.env."""
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# services/api/.env (independiente del directorio desde el que se arranque)
ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_PATH,
        env_file_encoding="utf-8",
        extra="ignore",
        # Un error de validación no puede escribir una clave en los logs
        hide_input_in_errors=True,
    )

    # Obligatoria: sin valor por defecto, la API no arranca si falta
    SECRET_KEY: str
    # Solo mientras se rota la clave: la anterior sigue validando las sesiones ya abiertas, pero
    # no firma nada (docs/security/secret-rotation.md)
    SECRET_KEY_PREVIOUS: str | None = None
    # Inventario (Hito 5): cadena PostgreSQL de Supabase (Transaction pooler, URI).
    # Obligatoria como SECRET_KEY: sin ella la API no arranca
    DATABASE_URL: str

    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    # Recuperación de contraseña (AUTH-03). Sin RESEND_API_KEY no se envían emails
    # (la API arranca igual y lo avisa en los logs)
    RESEND_API_KEY: str | None = None
    # Remitente de pruebas de Resend: solo entrega al email de la cuenta de Resend
    EMAIL_FROM: str = "Nexova <onboarding@resend.dev>"
    FRONTEND_URL: str = "http://localhost:3001"
    RESET_TOKEN_EXPIRE_MINUTES: int = 30

    # Quiénes aprueban un mensaje a un proveedor (BRIEFING de supplier-contracts): Javier Almeida, y
    # Laura Mendoza si el contrato pasa de 150.000 EUR al año. Son personas, no un rol
    OPERATIONS_APPROVER_EMAIL: str = "javier.almeida@nexova.example"
    CEO_EMAIL: str = "laura.mendoza@nexova.example"

    # Cierre mensual (BRIEFING de financial-close): quién lo revisa y a quién se manda después
    CLOSE_REVIEWER_EMAIL: str = "tom.reeves@nexova.example"
    CLOSE_RECIPIENTS: list[str] = [
        "laura.mendoza@nexova.example", "javier.almeida@nexova.example", "marcos.ibanez@nexova.example",
        "elena.vargas@nexova.example", "roberto.diaz@nexova.example", "patricia.solis@nexova.example",
        "carmen.ruiz@nexova.example", "sergio.molina@nexova.example",
    ]

    # Candidatos: entrar con LinkedIn. Sin estas dos claves el botón responde "no disponible"
    LINKEDIN_CLIENT_ID: str | None = None
    LINKEDIN_CLIENT_SECRET: str | None = None
    # Página del portal a la que vuelve LinkedIn. Es la única que se acepta
    OAUTH_REDIRECT_URI: str = "http://localhost:3001/auth/callback/linkedin"
    LINKEDIN_AUTHORIZATION_URL: str = "https://www.linkedin.com/oauth/v2/authorization"
    LINKEDIN_TOKEN_URL: str = "https://www.linkedin.com/oauth/v2/accessToken"
    LINKEDIN_USERINFO_URL: str = "https://api.linkedin.com/v2/userinfo"

    # Servidor MCP (mcps/company-tools). Esta API emite sus tokens y el agente es su cliente
    OAUTH_ISSUER: str = "http://localhost:8000"
    MCP_URL: str = "http://localhost:8010/mcp"
    # Para quién son los tokens (`aud`): la dirección con la que se anuncia el servidor
    MCP_RESOURCE: str = "http://localhost:8010/mcp"

    # Orígenes permitidos por CORS (en .env, como lista JSON). Los tests e2e del
    # backoffice añaden su propio puerto
    CORS_ORIGINS: list[str] = ["http://localhost:3000", "http://localhost:3001"]

    @field_validator("SECRET_KEY_PREVIOUS", mode="before")
    @classmethod
    def _empty_is_none(cls, value: str | None) -> str | None:
        return value or None

    @field_validator("SECRET_KEY", "SECRET_KEY_PREVIOUS")
    @classmethod
    def _hard_to_guess(cls, value: str | None) -> str | None:
        """Quien adivine esta clave firma tokens de cualquier usuario, también de un admin."""
        if value is not None and (len(value) < 32 or len(set(value)) < 10):
            raise ValueError("SECRET_KEY es demasiado débil. Genera una con: openssl rand -hex 32")
        return value


settings = Settings()
