from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]

EMBEDDING_DIMENSIONS = 1024


class Settings(BaseSettings):
    database_url: str
    cookie_secure: bool = False
    session_ttl_days: int = 30
    session_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    cors_origins: str = ""

    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: str = "ollama"
    llm_chat_model: str = "qwen3:14b"
    llm_embedding_model: str = "qwen3-embedding-cpu"
    llm_embedding_dimensions: int = EMBEDDING_DIMENSIONS
    llm_timeout_seconds: float = 120.0
    llm_max_output_tokens: int = 700
    llm_temperature: float = 0.7
    llm_system_suffix: str = ""
    llm_disable_thinking: bool = False
    llm_frequency_penalty: float = 0.0

    moderation_model: str = "glm-5.3-flash"
    moderation_enabled: bool = False
    moderation_timeout_seconds: float = 15.0
    moderation_max_tokens: int = 200
    moderation_temperature: float = 0.0

    retrieval_top_k: int = 4
    retrieval_max_distance: float = 0.6
    retrieval_relative_margin: float = 0.12
    recent_message_limit: int = 12
    max_message_length: int = 4000
    chat_rate_limit_per_minute: int = 30
    auth_rate_limit_per_minute: int = 60

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]

    @model_validator(mode="after")
    def validate_deploy_safety(self) -> Settings:
        if self.session_cookie_samesite == "none" and not self.cookie_secure:
            raise ValueError(
                "SESSION_COOKIE_SAMESITE=none требует COOKIE_SECURE=true: "
                "браузеры отклоняют SameSite=None cookie без Secure, "
                "и авторизация перестанет работать"
            )

        for origin in self.cors_origin_list:
            if "*" in origin:
                raise ValueError(
                    f"CORS_ORIGINS не может содержать wildcard ({origin}): "
                    "API использует cookie-сессии, поэтому credentialed-CORS "
                    "допустим только для явно перечисленных origin"
                )

        if self.llm_embedding_dimensions != EMBEDDING_DIMENSIONS:
            raise ValueError(
                "LLM_EMBEDDING_DIMENSIONS="
                f"{self.llm_embedding_dimensions} не совпадает со схемой "
                f"srd_chunks.embedding ({EMBEDDING_DIMENSIONS}). Для другой "
                "размерности обновите EMBEDDING_DIMENSIONS, создайте миграцию "
                "и заново импортируйте SRD-корпус"
            )

        if self.retrieval_top_k < 1:
            raise ValueError(
                f"RETRIEVAL_TOP_K={self.retrieval_top_k} должен быть не меньше 1"
            )
        for variable, value in (
            ("RETRIEVAL_MAX_DISTANCE", self.retrieval_max_distance),
            ("RETRIEVAL_RELATIVE_MARGIN", self.retrieval_relative_margin),
        ):
            if not 0.0 <= value <= 2.0:
                raise ValueError(
                    f"{variable}={value} должен быть в диапазоне 0..2: "
                    "граница отсекает нерелевантные фрагменты SRD; значение 2 "
                    "отключает только этот порог, оба порога 2 отключают лишь "
                    "фильтрацию по расстоянию"
                )

        return self


settings = Settings()
