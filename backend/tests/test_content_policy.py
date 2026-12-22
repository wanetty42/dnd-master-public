
from app.services.content_policy import SAFE_REDIRECT


def test_safe_redirect_is_short_and_non_graphic() -> None:
    assert "безопасности" in SAFE_REDIRECT
    assert len(SAFE_REDIRECT) < 300
