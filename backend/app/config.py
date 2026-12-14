from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    database_url: str = "sqlite:///./sdlc_ai.db"
    ai_mode: Literal["auto", "demo", "live"] = "auto"
    ai_api_key: str = Field(default="", repr=False, exclude=True)
    ai_api_key_file: Path | None = None
    ai_model: str = "gpt-4o-mini"
    ai_base_url: str = "https://api.openai.com/v1"
    reviewer_tokens: dict[str, SecretStr] = {}
    model_config = SettingsConfigDict(
        env_file=".env", env_ignore_empty=True, extra="ignore", hide_input_in_errors=True
    )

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
