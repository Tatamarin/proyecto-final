import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import certifi
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


def normalize_database_url(value: str) -> str:
    """Acepta el formato de la consola de Neon con el controlador psycopg 3."""
    value = value.strip()
    if value.startswith(("postgres://", "postgresql://")):
        return "postgresql+psycopg://" + value.split("://", 1)[1]
    return value


def neon_url(value: str) -> str:
    """Una sola conexión directa para Alembic y el pequeño pool de la aplicación."""
    try:
        url = make_url(normalize_database_url(value))
        host = url.host or ""
        if (
            url.drivername != "postgresql+psycopg"
            or not re.fullmatch(r"ep-[a-z0-9-]+(?:\.[a-z0-9-]+)+\.neon\.tech", host)
            or url.port not in (None, 5432)
            or "-pooler." in host
            or not all((url.username, url.password, url.database))
            or url.query.get("sslmode") not in {"require", "verify-full"}
            or set(url.query) - {"sslmode", "channel_binding"}
        ):
            raise ValueError
    except (ValueError, ArgumentError):
        raise ValueError("Usa la URL directa de Neon con sslmode=require y sin pooling") from None
    return url.update_query_dict({
        "sslmode": "verify-full", "sslrootcert": certifi.where(), "channel_binding": "require",
    }).render_as_string(hide_password=False)


class Settings(BaseSettings):
    database_url: str = Field(default="sqlite:///./sdlc_ai.db", repr=False, exclude=True)
    app_env: Literal["local", "production"] = "local"
    render: bool = False
    render_external_url: str = ""
    ai_daily_limit: int = Field(default=20, ge=0, le=1000)
    ai_mode: Literal["auto", "demo", "live"] = "auto"
    ai_api_key: str = Field(default="", repr=False, exclude=True)
    ai_api_key_file: Path | None = None
    ai_model: str = "gpt-4o-mini"
    ai_base_url: str = "https://api.openai.com/v1"
    reviewer_tokens: dict[str, SecretStr] = {}
    model_config = SettingsConfigDict(
        env_file=".env", env_ignore_empty=True, extra="ignore", hide_input_in_errors=True
    )

    @property
    def production(self) -> bool:
        return self.render or self.app_env == "production" or bool(self.render_external_url)

    @field_validator("database_url")
    @classmethod
    def database_driver(cls, value: str) -> str:
        return normalize_database_url(value)

    @model_validator(mode="after")
    def secure_deployment(self):
        if not self.production:
            return self
        self.render_external_url = self.render_external_url.rstrip("/")
        origin = urlsplit(self.render_external_url)
        if not origin.hostname or self.render_external_url != f"https://{origin.hostname}":
            raise ValueError("Se requiere RENDER_EXTERNAL_URL con el origen HTTPS público")
        if self.ai_mode != "live" or self.ai_base_url.rstrip("/") != "https://api.openai.com/v1":
            raise ValueError("El despliegue requiere AI_MODE=live y el servicio oficial de OpenAI")
        self.database_url = neon_url(self.database_url)
        return self

    @model_validator(mode="after")
    def configure_provider(self):
        if self.ai_mode != "demo" and self.ai_api_key_file is not None:
            self.ai_api_key = self.ai_api_key_file.read_text(encoding="utf-8-sig").strip()
            if not self.ai_api_key:
                raise ValueError("AI_API_KEY_FILE está vacío")
        if self.ai_mode == "live" and not self.ai_api_key.strip():
            raise ValueError("AI_MODE=live requiere AI_API_KEY o AI_API_KEY_FILE")
        return self

    @property
    def uses_live_provider(self) -> bool:
        return self.ai_mode != "demo" and bool(self.ai_api_key.strip())

settings = Settings()
