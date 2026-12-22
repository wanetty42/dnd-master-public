
from httpx import AsyncClient

from app.services.llm import ProviderUnavailableError
from tests.fakes import (
    FakeChatProvider,
    FakeInspirationProvider,
    FakeModerationProvider,
)

PASSWORD = "correct horse battery staple"

AWARD_TEXT = "Я бросаюсь наперерез телеге, чтобы спасти ребёнка."


def character_payload() -> dict:
    return {
        "name": "Ariel",
        "level": 1,
        "species": "Elf",
        "character_class": "Wizard",
        "background": "Sage",
        "ability_score_method": "manual",
        "background_ability_bonus": {"constitution": 2, "intelligence": 1},
        "strength": 8,
        "dexterity": 14,
        "constitution": 12,
        "intelligence": 16,
        "wisdom": 10,
        "charisma": 10,
        "data": {"skills": ["Arcana", "History"]},
    }


async def register_and_login(client: AsyncClient, email: str) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": PASSWORD,
            "display_name": "Test User",
        },
    )
    assert response.status_code == 201, response.text
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text


async def setup_campaign(client: AsyncClient) -> tuple[str, str]:
    await register_and_login(client, "hero@example.com")
    response = await client.post("/api/v1/characters", json=character_payload())
    assert response.status_code == 201, response.text
    character_id = response.json()["id"]

    response = await client.post(
        "/api/v1/campaigns",
        json={"name": "Lost Mine", "character_id": character_id},
    )
    assert response.status_code == 201, response.text
    return character_id, response.json()["id"]


async def character_inspiration(
    client: AsyncClient,
    character_id: str,
) -> bool:
    response = await client.get(f"/api/v1/characters/{character_id}")
    assert response.status_code == 200, response.text
    return response.json()["inspiration"]


async def test_master_award_flips_flag_and_announces_it(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
    fake_inspiration: FakeInspirationProvider,
) -> None:
    character_id, campaign_id = await setup_campaign(client)
    fake_inspiration.award_next = True

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={"content": AWARD_TEXT, "client_message_id": "inspire-me"},
    )
    assert response.status_code == 200, response.text
    exchange = response.json()
    assert exchange["inspiration_awarded"] is True
    assert await character_inspiration(client, character_id) is True

    assert len(fake_inspiration.calls) == 1
    assert AWARD_TEXT in fake_inspiration.calls[0][1].content
    answer_system = fake_chat.answer_calls[-1][0].content
    assert "выдал персонажу вдохновение" in answer_system

    messages = await client.get(f"/api/v1/campaigns/{campaign_id}/messages")
    user_message = next(
        item for item in messages.json() if item["role"] == "user"
    )
    assert user_message["content"] == AWARD_TEXT


async def test_no_award_keeps_flag_false(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
    fake_inspiration: FakeInspirationProvider,
) -> None:
    character_id, campaign_id = await setup_campaign(client)

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={"content": "Я осматриваю комнату.", "client_message_id": "no-award"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["inspiration_awarded"] is False
    assert await character_inspiration(client, character_id) is False
    assert len(fake_inspiration.calls) == 1
    assert "не выдавал вдохновение" in fake_chat.answer_calls[-1][0].content


async def test_already_inspired_skips_verdict_and_award(
    client: AsyncClient,
    fake_inspiration: FakeInspirationProvider,
) -> None:
    character_id, campaign_id = await setup_campaign(client)
    response = await client.patch(
        f"/api/v1/characters/{character_id}/sheet",
        json={"inspiration": True},
    )
    assert response.status_code == 200, response.text
    fake_inspiration.award_next = True

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={"content": AWARD_TEXT, "client_message_id": "already"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["inspiration_awarded"] is False
    assert fake_inspiration.calls == []
    assert await character_inspiration(client, character_id) is True


async def test_inspiration_provider_failure_is_fail_open(
    client: AsyncClient,
    fake_inspiration: FakeInspirationProvider,
) -> None:
    character_id, campaign_id = await setup_campaign(client)
    fake_inspiration.fail_next = ProviderUnavailableError("judge down")

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={"content": AWARD_TEXT, "client_message_id": "judge-down"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["inspiration_awarded"] is False
    assert await character_inspiration(client, character_id) is False
    assert len(fake_inspiration.calls) == 1


async def test_replay_does_not_call_verdict_again(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
    fake_moderation: FakeModerationProvider,
    fake_inspiration: FakeInspirationProvider,
) -> None:
    character_id, campaign_id = await setup_campaign(client)
    fake_inspiration.award_next = True
    payload = {
        "content": AWARD_TEXT,
        "client_message_id": "replay-inspiration",
    }

    first = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json=payload,
    )
    assert first.status_code == 200, first.text
    assert first.json()["inspiration_awarded"] is True
    assert len(fake_inspiration.calls) == 1
    moderation_calls = len(fake_moderation.calls)
    answer_calls = len(fake_chat.answer_calls)

    second = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json=payload,
    )
    assert second.status_code == 200, second.text
    assert second.json()["inspiration_awarded"] is True
    assert second.json()["assistant_message"]["id"] == (
        first.json()["assistant_message"]["id"]
    )
    assert len(fake_inspiration.calls) == 1
    assert len(fake_moderation.calls) == moderation_calls
    assert len(fake_chat.answer_calls) == answer_calls
    assert await character_inspiration(client, character_id) is True


async def test_safe_redirect_reverts_award(
    client: AsyncClient,
    fake_moderation: FakeModerationProvider,
    fake_inspiration: FakeInspirationProvider,
) -> None:
    character_id, campaign_id = await setup_campaign(client)
    fake_inspiration.award_next = True
    fake_moderation.block_on_calls = {3}

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={"content": AWARD_TEXT, "client_message_id": "safe-redirect"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["inspiration_awarded"] is False
    assert await character_inspiration(client, character_id) is False


