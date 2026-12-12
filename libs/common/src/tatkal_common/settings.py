"""Base settings shared by every service (plan §5.7). Values come from environment variables."""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class BaseServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False)

    SERVICE_NAME: str = "unknown"
    VERSION: str = "dev"
    POD_NAME: str | None = None
    LOG_LEVEL: str = "INFO"
    LOG_FILE: str = ""
    RUN_BACKGROUND: bool = True
    UVICORN_WORKERS: int = Field(default=2, ge=1, le=32)

    def version_info(self) -> dict[str, str]:
        return {"service": self.SERVICE_NAME, "version": self.VERSION, "git_sha": self.VERSION}
