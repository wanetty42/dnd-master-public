import pytest
from pydantic import ValidationError

from app.core.config import EMBEDDING_DIMENSIONS, Settings

BASE_SETTINGS = {
    "database_url": "postgresql+psycopg://dnd:dnd@localhost:5433/dnd",
}


def build_settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **{**BASE_SETTINGS, **overrides})


def test_samesite_none_requires_secure_cookie() -> None:
    with pytest.raises(ValidationError) as excinfo:
        build_settings(session_cookie_samesite="none", cookie_secure=False)
    assert "COOKIE_SECURE" in str(excinfo.value)


def test_default_cookie_settings_are_allowed() -> None:
    settings = build_settings()
    assert settings.session_cookie_samesite == "lax"
    assert settings.cookie_secure is False


def test_wildcard_cors_origin_is_rejected() -> None:
    with pytest.raises(ValidationError) as excinfo:
        build_settings(cors_origins="*")
    assert "wildcard" in str(excinfo.value)

    with pytest.raises(ValidationError):
        build_settings(
            cors_origins="http://localhost:5173,https://*.example.com"
        )


def test_embedding_dimensions_must_match_schema() -> None:
    with pytest.raises(ValidationError) as excinfo:
        build_settings(llm_embedding_dimensions=EMBEDDING_DIMENSIONS + 1)
    assert "srd_chunks.embedding" in str(excinfo.value)

    settings = build_settings(llm_embedding_dimensions=EMBEDDING_DIMENSIONS)
    assert settings.llm_embedding_dimensions == EMBEDDING_DIMENSIONS


def test_default_llm_url_is_local_ollama() -> None:
    settings = build_settings()
    assert settings.llm_base_url == "http://localhost:11434/v1"


def test_moderation_defaults() -> None:
    settings = build_settings()
    assert settings.moderation_model == "glm-5.3-flash"
    assert settings.moderation_enabled is False
    assert settings.moderation_timeout_seconds == 15.0
    assert settings.moderation_max_tokens == 200
    assert settings.moderation_temperature == 0.0
    assert settings.llm_disable_thinking is False
    assert settings.llm_frequency_penalty == 0.0


def test_retrieval_defaults() -> None:
    settings = build_settings()
    assert settings.retrieval_top_k == 4
    assert settings.retrieval_max_distance == 0.6
    assert settings.retrieval_relative_margin == 0.12


def test_retrieval_top_k_must_be_positive() -> None:
    with pytest.raises(ValidationError) as excinfo:
        build_settings(retrieval_top_k=0)
    assert "RETRIEVAL_TOP_K" in str(excinfo.value)
