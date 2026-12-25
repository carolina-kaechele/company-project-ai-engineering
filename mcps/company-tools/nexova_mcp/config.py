"""Configuración, leída de mcps/company-tools/.env."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[1] / ".env", extra="ignore", hide_input_in_errors=True
    )

    # La API de Nexova: emite los tokens y tiene los datos
    NEXOVA_API_URL: str = "http://localhost:8000"
    MCP_RESOURCE: str = "http://localhost:8010/mcp"
    # Obligatorio: sin él no se pueden cambiar tokens, y el servidor no arranca
    MCP_CLIENT_SECRET: str
    PORT: int = 8010


settings = Settings()
