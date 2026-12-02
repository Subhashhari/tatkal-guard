"""Bot-detector contracts: client telemetry, score request/response, model metadata (plan §5.5)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from tatkal_contracts.types import UserId


class Telemetry(BaseModel):
    """Behavioural telemetry collected by the UI. Every field is optional on the wire;
    missing values map to the bot-like extreme during feature extraction."""

    model_config = ConfigDict(extra="ignore")

    form_fill_ms: int | None = Field(default=None, ge=0)
    page_dwell_ms: int | None = Field(default=None, ge=0)
    mouse_moves: int | None = Field(default=None, ge=0)
    key_presses: int | None = Field(default=None, ge=0)
    paste_used: bool | None = None
    js_enabled: bool | None = None


class BotScoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    user_id: UserId
    client_ip: str = Field(min_length=1, max_length=64)
    user_agent: str | None = Field(default=None, max_length=512)
    train_id: str = Field(min_length=1, max_length=64)
    admission_age_ms: int | None = Field(default=None, ge=0)
    telemetry: Telemetry = Field(default_factory=Telemetry)


class BotScoreResponse(BaseModel):
    bot_probability: float = Field(ge=0.0, le=1.0)
    is_bot: bool
    threshold: float = Field(ge=0.0, le=1.0)
    model_version: str
    reasons: list[str]


class ModelMetadata(BaseModel):
    """Contents of metadata.json written next to model.joblib."""

    model_version: str
    git_sha: str
    trained_at: datetime
    feature_names: list[str]
    threshold: float = Field(ge=0.0, le=1.0)
    seed: int
    metrics: dict[str, float] = Field(default_factory=dict)
