from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)

    source: Literal["demo", "jira", "github"] = Field("github", alias="THREADLINE_SOURCE")
    model_mode: Literal["demo", "extractive", "llm"] = Field(
        "extractive", alias="THREADLINE_MODEL_MODE"
    )
    project: str = Field("GH", alias="THREADLINE_PROJECT", pattern=r"^[A-Z][A-Z0-9_]{0,29}$")
    github_repo: str = Field(
        "fastapi/fastapi",
        alias="THREADLINE_GITHUB_REPO",
        pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$",
    )
    github_token: str = Field("", alias="GITHUB_TOKEN", repr=False)
    environment: Literal["local", "production", "test"] = Field("local", alias="THREADLINE_ENV")
    allowed_hosts: list[str] = Field(
        default_factory=lambda: ["localhost", "127.0.0.1", "testserver"],
        alias="THREADLINE_ALLOWED_HOSTS",
    )
    public_origin: str = Field("", alias="THREADLINE_PUBLIC_ORIGIN")
    auth_username: str = Field("", alias="THREADLINE_AUTH_USERNAME")
    auth_password: str = Field("", alias="THREADLINE_AUTH_PASSWORD", repr=False)
    requests_per_hour: int = Field(12, ge=1, le=120, alias="THREADLINE_REQUESTS_PER_HOUR")
    database_url: str = Field("", alias="DATABASE_URL", repr=False)
    data_dir: Path = Field(Path(".threadline"), alias="THREADLINE_DATA_DIR")
    demo_file: Path | None = Field(None, alias="THREADLINE_DEMO_FILE")
    model: str = Field("gpt-4.1-mini", alias="THREADLINE_MODEL")
    model_base_url: str = Field("https://api.openai.com/v1", alias="THREADLINE_MODEL_BASE_URL")
    api_key: str = Field(
        "", validation_alias=AliasChoices("MODEL_API_KEY", "OPENAI_API_KEY"), repr=False
    )
    jira_base_url: str = Field("", alias="JIRA_BASE_URL")
    jira_email: str = Field("", alias="JIRA_EMAIL", repr=False)
    jira_api_token: str = Field("", alias="JIRA_API_TOKEN", repr=False)
    otel_endpoint: str = Field("", alias="OTEL_EXPORTER_OTLP_ENDPOINT")

    @model_validator(mode="after")
    def validate_live_settings(self):
        if self.source == "demo" and self.environment != "test":
            raise ValueError("Fictional data is allowed only in the test environment")
        if self.environment == "production":
            if not self.database_url.startswith(("postgresql://", "postgres://")):
                raise ValueError("Production requires a persistent PostgreSQL DATABASE_URL")
            if self.source == "demo" or self.model_mode != "llm":
                raise ValueError("Production requires a live source and LLM mode")
            origin = urlparse(self.public_origin)
            if origin.scheme != "https" or not origin.hostname or origin.path not in ("", "/"):
                raise ValueError("Production requires an HTTPS THREADLINE_PUBLIC_ORIGIN")
            if origin.hostname not in self.allowed_hosts or "*" in self.allowed_hosts:
                raise ValueError(
                    "Allow the exact deployment hostname; wildcard hosts are forbidden"
                )
            if not self.auth_username or len(self.auth_password) < 24:
                raise ValueError(
                    "Production requires a username and a password of at least 24 characters"
                )
        if self.source == "jira":
            url = urlparse(self.jira_base_url)
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username
                or url.path not in ("", "/")
                or url.query
                or url.fragment
            ):
                raise ValueError("JIRA_BASE_URL must be an HTTPS origin")
            if not self.jira_email or not self.jira_api_token:
                raise ValueError("Live Jira requires JIRA_EMAIL and JIRA_API_TOKEN")
        if self.model_mode == "llm" and not self.api_key:
            raise ValueError("LLM mode requires MODEL_API_KEY")
        return self

    @property
    def scope(self) -> str:
        if self.source == "github":
            return f"github:{self.github_repo.lower()}:{self.project}"
        return f"{self.source}:{self.jira_base_url.rstrip('/')}:{self.project}"

    @property
    def fixture_path(self) -> Path:
        return self.demo_file or self.data_dir / "demo.json"
