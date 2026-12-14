"""Application settings loaded from environment variables."""

from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal, Self

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


@dataclass(frozen=True)
class LlmConfig:
    """Resolved LLM provider settings (never log `api_key`)."""

    provider: Literal["openai", "azure"]
    model: str
    api_key: SecretStr
    endpoint: str | None
    api_version: str | None


class Settings(BaseSettings):
    """All configuration from docs/spec.md section 10."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    llm_provider: Literal["openai", "azure"] | None = Field(
        default=None, validation_alias="LLM_PROVIDER"
    )
    openai_api_key: str | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    llm_model: str | None = Field(
        default=None,
        validation_alias=AliasChoices("LLM_MODEL", "OPENAI_MODEL"),
    )
    llm_temperature: float | None = Field(
        default=0.6,
        validation_alias=AliasChoices("LLM_TEMPERATURE", "OPENAI_TEMPERATURE"),
    )
    llm_reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = Field(
        default=None,
        validation_alias="LLM_REASONING_EFFORT",
    )
    azure_openai_endpoint: str | None = Field(
        default=None, validation_alias="AZURE_OPENAI_ENDPOINT"
    )
    azure_openai_api_key: str | None = Field(default=None, validation_alias="AZURE_OPENAI_API_KEY")
    azure_openai_api_version: str = Field(
        default="2025-04-01-preview",
        validation_alias="AZURE_OPENAI_API_VERSION",
    )
    router_model: str | None = Field(default=None, validation_alias="ROUTER_MODEL")
    router_min_confidence: float = Field(default=0.6, validation_alias="ROUTER_MIN_CONFIDENCE")

    otp_mock_code: str = Field(default="1234", validation_alias="OTP_MOCK_CODE")
    max_upload_mb: int = Field(default=5, validation_alias="MAX_UPLOAD_MB")
    upload_dir: str = Field(default="./.uploads", validation_alias="UPLOAD_DIR")
    session_ttl_minutes: int = Field(default=120, validation_alias="SESSION_TTL_MINUTES")
    rate_limit_session: str = Field(default="30/minute", validation_alias="RATE_LIMIT_SESSION")
    rate_limit_ip: str = Field(default="60/minute", validation_alias="RATE_LIMIT_IP")
    cors_origins: str = Field(
        default="http://localhost:5173",
        validation_alias="CORS_ORIGINS",
    )
    log_level: str = Field(default="INFO", validation_alias="LOG_LEVEL")
    # ---- Simulated Cenomi and dev tools (L3 §3.1–3.4) ----------------------------
    # Which implementations back the services. Only `mock` exists in the POC.
    integrations: Literal["mock", "sandbox", "live"] = Field(
        default="mock", validation_alias="INTEGRATIONS"
    )
    # Dev-only endpoints: /api/dev/outbox and /api/dev/audit/{id}. Mock integrations only.
    dev_tools: bool = Field(default=False, validation_alias="DEV_TOOLS")
    # Day R5: seed the three demo cases (app/demo_seed.py) on start when there is no case, and
    # again after POST /api/dev/reset. Dev tools only; `make demo` turns it on.
    demo_seed: bool = Field(default=False, validation_alias="DEMO_SEED")
    # Fault injection for mocks: "service:kind[:count],..." (kind: timeout|unavailable|rejected).
    mock_faults: str = Field(default="", validation_alias="MOCK_FAULTS")
    # Where restart-safe snapshots live (sessions, mock systems, audit). Empty = memory only.
    data_dir: str | None = Field(default=None, validation_alias="DATA_DIR")
    # Links in emails and SMS point at the frontend.
    public_base_url: str = Field(
        default="http://localhost:5173", validation_alias="PUBLIC_BASE_URL"
    )
    # Signs verification, resume and tracking links (HMAC-SHA256). Set a real secret outside dev.
    token_secret: str = Field(default="dev-only-change-me", validation_alias="RESUME_TOKEN_SECRET")
    email_link_ttl_hours: int = Field(default=72, validation_alias="EMAIL_LINK_TTL_HOURS")
    resume_ttl_days: int = Field(default=7, validation_alias="RESUME_TTL_DAYS")
    track_ttl_days: int = Field(default=365, validation_alias="TRACK_TTL_DAYS")
    # Human handoff (L3 §3.6): what the handoff card shows, and where mock cases are sent.
    # Placeholders until Cenomi confirms the real call-centre details.
    call_centre_phone: str = Field(default="+966 11 000 0000", validation_alias="CALL_CENTRE_PHONE")
    call_centre_email: str = Field(
        default="leasing-callcentre@example.com", validation_alias="CALL_CENTRE_EMAIL"
    )
    call_centre_hours: str = Field(
        default="Sunday to Thursday, 9 am to 5 pm (Riyadh time)",
        validation_alias="CALL_CENTRE_HOURS",
    )

    # Business-rule policy file (L3 §3.7); empty = the packaged app/policy/policy.yaml.
    policy_path: str | None = Field(default=None, validation_alias="POLICY_PATH")
    # Master data source (L3 §3.8): the generated seed JSON, or Cenomi's (stub until access).
    master_data_source: Literal["seed", "cenomi"] = Field(
        default="seed",
        validation_alias="MASTER_DATA_SOURCE",
    )
    # ---- Review lifecycle (L4) ----------------------------------------------------------
    # The reviewer console and /api/review/* (mock integrations only).
    reviewer_console: bool = Field(default=False, validation_alias="REVIEWER_CONSOLE")
    # Attempts to send an approved lead to Yardi before the case is flagged for operations.
    yardi_max_attempts: int = Field(default=3, ge=1, le=10, validation_alias="YARDI_MAX_ATTEMPTS")
    # The backend's own address, for links that hit the API (the mock Azure AD accept link).
    public_api_url: str = Field(default="http://localhost:8000", validation_alias="PUBLIC_API_URL")
    case_ttl_days: int = Field(default=30, validation_alias="CASE_TTL_DAYS")
    # Testing only: treat the model as unavailable, so every turn runs in form mode (L3 §3.14).
    form_mode: bool = Field(default=False, validation_alias="FORM_MODE")
    # Intake channels (mock integrations only): the call-centre console and Tenant Central.
    callcentre_console: bool = Field(default=False, validation_alias="CALLCENTRE_CONSOLE")
    tenant_portal: bool = Field(default=False, validation_alias="TENANT_PORTAL")
    # Proactive work (L5): a background tick evaluates triggers every N seconds.
    proactive_enabled: bool = Field(default=False, validation_alias="PROACTIVE_ENABLED")
    proactive_tick_seconds: int = Field(
        default=60, ge=5, le=3600, validation_alias="PROACTIVE_TICK_SECONDS"
    )
    agent_mode: Literal["openai", "scripted"] = Field(
        default="openai",
        validation_alias="AGENT_MODE",
    )
    # Durable state (M0 §10)
    state_backend: Literal["memory", "postgres"] = Field(
        default="memory",
        validation_alias="STATE_BACKEND",
    )
    database_url: str | None = Field(default=None, validation_alias="DATABASE_URL")
    turn_lease_seconds: int = Field(
        default=120, ge=30, le=600, validation_alias="TURN_LEASE_SECONDS"
    )
    # An upload or document removal waits this long for a chat turn in progress to finish
    # before answering 409 turn_in_progress (the agent may still be replying).
    upload_turn_wait_seconds: float = Field(
        default=30.0, ge=0, le=120, validation_alias="UPLOAD_TURN_WAIT_SECONDS"
    )
    draft_retention_days: int = Field(
        default=30, ge=1, le=365, validation_alias="DRAFT_RETENTION_DAYS"
    )
    agent_history_messages: int = Field(
        default=40,
        ge=10,
        le=200,
        validation_alias="AGENT_HISTORY_MESSAGES",
    )

    # Relay evaluation (relay-sia-integration docs/contract.md). Off by default: with
    # RELAY_ENABLED false the two Relay endpoints answer 404 and nothing else changes.
    relay_enabled: bool = Field(default=False, validation_alias="RELAY_ENABLED")
    # The Relay gateway on the private network, e.g. http://relay-gateway:8080.
    relay_gateway_url: str = Field(default="", validation_alias="RELAY_GATEWAY_URL")
    relay_project_id: str = Field(default="sia-eval", validation_alias="RELAY_PROJECT_ID")
    # Shared with the bridge plugin (X-Relay-Bridge). From a secret store; never committed.
    relay_bridge_token: SecretStr = Field(
        default=SecretStr(""), validation_alias="RELAY_BRIDGE_TOKEN"
    )
    # Signs the link tokens Relay sessions carry. From a secret store; never committed.
    relay_link_token_secret: SecretStr = Field(
        default=SecretStr(""), validation_alias="RELAY_LINK_TOKEN_SECRET"
    )
    # Relay agent ids the bridge serves (must match the bridge's SIA_BRIDGE_AGENTS): one per
    # chat. A chat whose agent isn't listed answers 404 relay_not_available.
    relay_agent_ids: str = Field(
        default="sia-intake,sia-assisted,sia-case,sia-reviewer", validation_alias="RELAY_AGENT_IDS"
    )
    relay_gateway_timeout_seconds: float = Field(
        default=10.0, gt=0, le=60, validation_alias="RELAY_GATEWAY_TIMEOUT_SECONDS"
    )
    # Evaluation E4 (spec §18): the tracking page's assistant, Relay's own model on SIA's
    # read-only tools. On only when both are set. RELAY_API_KEY is the Relay project's secret
    # key (rsk_…); RELAY_TOOLS_SIGNING_SECRET is the project's tools signing secret (rts_…),
    # checked on every tool call. Both from a secret store; never committed.
    relay_api_key: SecretStr = Field(default=SecretStr(""), validation_alias="RELAY_API_KEY")
    relay_tools_signing_secret: SecretStr = Field(
        default=SecretStr(""), validation_alias="RELAY_TOOLS_SIGNING_SECRET"
    )
    relay_track_agent_id: str = Field(default="sia-track", validation_alias="RELAY_TRACK_AGENT_ID")
    # E3/E5: speech-recognition language Relay uses when the applicant speaks English or Arabic
    # (a Relay session's speech_language; Relay >= #8). Empty = the gateway's default.
    relay_speech_language_en: str = Field(
        default="en",
        pattern=r"^([a-z]{2,3}(-[A-Za-z0-9]{2,8})?)?$",
        validation_alias="RELAY_SPEECH_LANGUAGE_EN",
    )
    relay_speech_language_ar: str = Field(
        default="ar-SA",
        pattern=r"^([a-z]{2,3}(-[A-Za-z0-9]{2,8})?)?$",
        validation_alias="RELAY_SPEECH_LANGUAGE_AR",
    )

    @field_validator("llm_temperature", mode="before")
    @classmethod
    def _empty_llm_temperature(cls, value: Any) -> Any:
        if value == "":
            return None
        return value

    @model_validator(mode="before")
    @classmethod
    def _coalesce_model_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        merged = dict(data)
        llm = merged.get("llm_model") or merged.get("LLM_MODEL")
        openai = merged.get("openai_model") or merged.get("OPENAI_MODEL")
        if llm:
            merged["llm_model"] = llm
        elif openai:
            merged["llm_model"] = openai
        merged.pop("openai_model", None)
        return merged

    @property
    def openai_model(self) -> str | None:
        """Alias for ``llm_model`` (backward compatibility)."""
        return self.llm_model

    @model_validator(mode="after")
    def _resolve_llm_defaults(self) -> Self:
        if self.llm_provider is None:
            provider: Literal["openai", "azure"] = (
                "azure" if self.azure_openai_endpoint else "openai"
            )
            object.__setattr__(self, "llm_provider", provider)
        return self

    @model_validator(mode="after")
    def _check_relay(self) -> Self:
        if not self.relay_enabled:
            return self
        missing = [
            name
            for name, value in (
                ("RELAY_GATEWAY_URL", self.relay_gateway_url.strip()),
                ("RELAY_BRIDGE_TOKEN", self.relay_bridge_token.get_secret_value()),
                ("RELAY_LINK_TOKEN_SECRET", self.relay_link_token_secret.get_secret_value()),
            )
            if not value
        ]
        if missing:
            raise ValueError(f"RELAY_ENABLED needs {', '.join(missing)}")
        if not self.relay_gateway_url.startswith(("http://", "https://")):
            raise ValueError("RELAY_GATEWAY_URL must be an http(s) URL")
        if len(self.relay_bridge_token.get_secret_value()) < 32:
            raise ValueError("RELAY_BRIDGE_TOKEN must be at least 32 characters")
        if len(self.relay_link_token_secret.get_secret_value()) < 32:
            raise ValueError("RELAY_LINK_TOKEN_SECRET must be at least 32 characters")
        api_key = self.relay_api_key.get_secret_value()
        signing = self.relay_tools_signing_secret.get_secret_value()
        if bool(api_key) != bool(signing):
            raise ValueError("RELAY_API_KEY and RELAY_TOOLS_SIGNING_SECRET go together")
        if api_key and not api_key.startswith("rsk_"):
            raise ValueError("RELAY_API_KEY must be a Relay secret key (rsk_…)")
        if signing and len(signing) < 32:
            raise ValueError("RELAY_TOOLS_SIGNING_SECRET must be at least 32 characters")
        return self

    @property
    def relay_track_enabled(self) -> bool:
        """The tracking page's Relay assistant (E4): Relay on, with a project key and secret."""
        return self.relay_enabled and bool(self.relay_api_key.get_secret_value())

    @property
    def relay_agent_id_list(self) -> list[str]:
        return [a.strip() for a in self.relay_agent_ids.split(",") if a.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        if not self.cors_origins.strip():
            return ["http://localhost:5173"]
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def require_llm(self) -> LlmConfig:
        """Return resolved LLM config or raise naming missing env vars for the chosen provider."""
        provider = self.llm_provider or ("azure" if self.azure_openai_endpoint else "openai")
        model = self.llm_model
        if not model:
            msg = "LLM_MODEL or OPENAI_MODEL must be set to run the agent"
            raise RuntimeError(msg)
        if provider == "openai":
            if not self.openai_api_key:
                msg = "OPENAI_API_KEY must be set to run the agent with LLM_PROVIDER=openai"
                raise RuntimeError(msg)
            return LlmConfig(
                provider="openai",
                model=model,
                api_key=SecretStr(self.openai_api_key),
                endpoint=None,
                api_version=None,
            )
        missing: list[str] = []
        if not self.azure_openai_endpoint:
            missing.append("AZURE_OPENAI_ENDPOINT")
        if not self.azure_openai_api_key:
            missing.append("AZURE_OPENAI_API_KEY")
        if missing:
            msg = f"{', '.join(missing)} must be set to run the agent with LLM_PROVIDER=azure"
            raise RuntimeError(msg)
        api_key = self.azure_openai_api_key
        endpoint = self.azure_openai_endpoint
        assert api_key is not None and endpoint is not None
        return LlmConfig(
            provider="azure",
            model=model,
            api_key=SecretStr(api_key),
            endpoint=endpoint,
            api_version=self.azure_openai_api_version,
        )

    def require_openai(self) -> tuple[str, str]:
        """Return (api_key, model) or raise if agent features need an LLM but env is missing."""
        cfg = self.require_llm()
        return cfg.api_key.get_secret_value(), cfg.model


@lru_cache
def get_settings() -> Settings:
    return Settings()
