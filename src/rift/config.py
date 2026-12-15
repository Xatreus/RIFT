import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RIFT_", env_file=".env", extra="ignore", hide_input_in_errors=True
    )
    production: bool = False
    metrics_key: SecretStr | None = None
    requests_per_minute: int = Field(120, ge=1, le=100000)
    max_body_bytes: int = Field(12_000_000, ge=128, le=32_000_000)
    max_inflight: int = Field(16, ge=1, le=512)
    read_timeout: float = Field(15, ge=1, le=120)
    max_pending_jobs: int = Field(100, ge=1, le=10000)
    database_url: str = Field(
        "sqlite+aiosqlite:///./rift.db", pattern=r"^(sqlite\+aiosqlite|postgresql\+asyncpg)://"
    )
    redis_url: str | None = Field(None, pattern=r"^rediss?://")
    otlp_endpoint: str | None = None
    inline_worker: bool = True
    api_key: SecretStr | None = None
    # When set, each namespace requires its own bearer credential.
    namespace_keys: dict[str, SecretStr] = {}
    embedding: str = Field("hash-v1", min_length=1)
    embedding_revision: str = "main"
    dimensions: int = Field(384, ge=32, le=2000)
    cross_encoder: str | None = None
    cross_revision: str = "main"
    device: Literal["cpu", "cuda", "mps"] = "cpu"
    batch_size: int = Field(32, ge=1, le=256)
    k1: float = Field(1.4, gt=0, le=4)
    b: float = Field(0.75, ge=0, le=1)
    working_ttl: int = Field(3600, ge=1)
    memory_quota: int = Field(1000, ge=1)
    working_budget: int = Field(4096, ge=1)
    half_life_days: float = Field(30, gt=0)
    provider: Literal["extractive", "ollama", "compatible"] = "extractive"
    model: str = "llama3.2:3b"
    provider_url: str = Field("http://127.0.0.1:11434", pattern=r"^https?://")
    provider_key: SecretStr | None = None
    request_timeout: float = Field(60, gt=0, le=600)
    cache_threshold: float = Field(1.0, ge=0.9, le=1.0)
    cache_seconds: int = Field(300, ge=0, le=86400)

    @property
    def version(self) -> str:
        return f"{self.embedding}@{self.embedding_revision}/{self.dimensions}"

    @model_validator(mode="after")
    def valid(self) -> "Settings":
        if self.database_url.startswith("postgresql") and self.dimensions != 384:
            raise ValueError("PostgreSQL HNSW schema requires 384 dimensions")
        for ns in self.namespace_keys:
            if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", ns):
                raise ValueError("Invalid namespace in RIFT_NAMESPACE_KEYS")
        for key in [self.api_key, self.metrics_key, *self.namespace_keys.values()]:
            if key is not None and len(key.get_secret_value()) < 16:
                raise ValueError("Use at least 16 characters for API keys")
        if self.production:
            if not self.database_url.startswith("postgresql") or not self.redis_url:
                raise ValueError("Production requires PostgreSQL and Redis")
            if self.inline_worker:
                raise ValueError("Run a separate worker in production")
            if not self.namespace_keys or self.api_key:
                raise ValueError(
                    "Set RIFT_NAMESPACE_KEYS and omit the shared API key in production"
                )
            keys = [k.get_secret_value() for k in self.namespace_keys.values()]
            if self.metrics_key:
                keys.append(self.metrics_key.get_secret_value())
            if len(set(keys)) != len(keys) or min(map(len, keys)) < 32:
                raise ValueError("Production keys must be distinct and at least 32 characters")
            if self.provider != "extractive":
                endpoint = urlsplit(self.provider_url)
                if (
                    not endpoint.hostname
                    or endpoint.username
                    or endpoint.query
                    or endpoint.fragment
                ):
                    raise ValueError("Invalid model server URL")
                if endpoint.scheme != "https" and endpoint.hostname not in {
                    "localhost",
                    "127.0.0.1",
                    "::1",
                }:
                    raise ValueError("Use HTTPS for remote inference in production")
        return self
