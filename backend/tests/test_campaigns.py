import asyncio
from uuid import UUID

from httpx import ASGITransport, AsyncClient

from app.core.config import EMBEDDING_DIMENSIONS
from app.main import app
from app.models import SrdChunk
from app.services.campaigns import add_message, get_campaign, list_messages
from app.services.content_policy import SAFE_REDIRECT
from app.services.game_master import _ensure_assistant_message
from app.services.game_master_checks import (
    _has_fabricated_mechanics,
    _has_language_corruption,
    _has_untranslated_terms,
)
from app.services.game_master_prompt import (
    LANGUAGE_RULES,
    SYSTEM_PROMPT,
    TERMINOLOGY_REMINDER,
)
from app.services.llm import ProviderUnavailableError
from tests.fakes import (
    FakeChatProvider,
    FakeEmbeddingProvider,
    FakeModerationProvider,
    FixedRollGenerator,
)

PASSWORD = "correct horse battery staple"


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


def campaign_payload(
    character_id: str,
    name: str = "Lost Mine",
    premise: str | None = None,
) -> dict:
    payload = {"name": name, "character_id": character_id}
    if premise is not None:
        payload["premise"] = premise
    return payload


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


async def create_character(client: AsyncClient) -> str:
    response = await client.post("/api/v1/characters", json=character_payload())
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def create_campaign(
    client: AsyncClient,
    character_id: str,
    premise: str | None = None,
) -> str:
    response = await client.post(
        "/api/v1/campaigns",
        json=campaign_payload(character_id, premise=premise),
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def setup_campaign(client: AsyncClient) -> tuple[str, str]:
    await register_and_login(client, "hero@example.com")
    character_id = await create_character(client)
    campaign_id = await create_campaign(client, character_id)
    return character_id, campaign_id


async def add_srd_chunk(db_session) -> SrdChunk:
    vector = [0.0] * EMBEDDING_DIMENSIONS
    vector[0] = 1.0
    chunk = SrdChunk(
        chunk_key="test-chunk-1",
        source="SRD 5.2.1",
        section="Using Ability Scores / Ability Checks",
        title="Ability Checks",
        content="An ability check tests a character's or monster's innate talent.",
        embedding=vector,
        license="CC BY 4.0",
        chunk_metadata={"source_url": "https://example.com/srd"},
    )
    db_session.add(chunk)
    await db_session.commit()
    await db_session.refresh(chunk)
    return chunk


async def add_distant_srd_chunk(db_session) -> SrdChunk:
    vector = [0.0] * EMBEDDING_DIMENSIONS
    vector[1] = 1.0
    chunk = SrdChunk(
        chunk_key="test-chunk-far",
        source="SRD 5.2.1",
        section="Spells / Unrelated",
        title="Unrelated Spell",
        content="A spell woven from different concepts.",
        embedding=vector,
        license="CC BY 4.0",
        chunk_metadata={"source_url": "https://example.com/srd"},
    )
    db_session.add(chunk)
    await db_session.commit()
    await db_session.refresh(chunk)
    return chunk


async def test_campaigns_require_authentication(client: AsyncClient) -> None:
    response = await client.get("/api/v1/campaigns")
    assert response.status_code == 401

    response = await client.post(
        "/api/v1/campaigns",
        json={"name": "Campaign", "character_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert response.status_code == 401


async def test_create_and_list_campaign(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
) -> None:
    character_id, campaign_id = await setup_campaign(client)

    response = await client.get("/api/v1/campaigns")
    assert response.status_code == 200
    campaigns = response.json()
    assert len(campaigns) == 1
    assert campaigns[0]["id"] == campaign_id
    assert campaigns[0]["character_id"] == character_id
    assert campaigns[0]["premise"] is None
    assert campaigns[0]["summary"]["facts"] == ["Герой вошёл в подземелье"]
    assert campaigns[0]["summary"]["open_threads"] == ["Дверь заперта"]

    response = await client.get(f"/api/v1/campaigns/{campaign_id}/messages")
    assert response.status_code == 200
    messages = response.json()
    assert len(messages) == 1
    assert messages[0]["role"] == "assistant"
    assert messages[0]["sequence"] == 1
    assert messages[0]["content"] == fake_chat.intro_response
    assert messages[0]["roll"] is None
    assert messages[0]["sources"] == []

    response = await client.delete(f"/api/v1/campaigns/{campaign_id}")
    assert response.status_code == 204

    response = await client.get(f"/api/v1/campaigns/{campaign_id}")
    assert response.status_code == 404


async def test_campaign_creation_populates_memory_from_intro(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
) -> None:
    await register_and_login(client, "intro-memory@example.com")
    character_id = await create_character(client)

    response = await client.post(
        "/api/v1/campaigns",
        json=campaign_payload(character_id),
    )
    assert response.status_code == 201, response.text
    campaign_id = response.json()["id"]

    assert len(fake_chat.summary_calls) == 1
    summary_prompt = fake_chat.summary_calls[0][1].content
    assert f"assistant: {fake_chat.intro_response}" in summary_prompt
    assert "user:" not in summary_prompt
    summary_index = fake_chat.calls.index(fake_chat.summary_calls[0])
    assert fake_chat.disable_thinking_options[summary_index] is False

    response = await client.get(f"/api/v1/campaigns/{campaign_id}")
    summary = response.json()["summary"]
    assert summary["facts"] == ["Герой вошёл в подземелье"]
    assert summary["npcs"] == ["Страж ворот"]
    assert summary["locations"] == ["Подземелье"]


async def test_campaign_creation_survives_summary_failure(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
) -> None:
    await register_and_login(client, "intro-memory-fail@example.com")
    character_id = await create_character(client)
    fake_chat.fail_next_summary = ProviderUnavailableError("summary down")

    response = await client.post(
        "/api/v1/campaigns",
        json=campaign_payload(character_id),
    )
    assert response.status_code == 201, response.text
    campaign_id = response.json()["id"]
    assert fake_chat.fail_next_summary is None
    assert len(fake_chat.summary_calls) == 1

    response = await client.get(f"/api/v1/campaigns/{campaign_id}")
    assert response.json()["summary"]["facts"] == []


async def test_intro_untranslated_terms_are_retried(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
) -> None:
    await register_and_login(client, "intro-terms@example.com")
    character_id = await create_character(client)
    clean_intro = fake_chat.intro_response
    fake_chat.intro_responses = [
        f"Ваш патрон говорит о pact. {clean_intro}",
        clean_intro,
    ]

    response = await client.post(
        "/api/v1/campaigns",
        json=campaign_payload(character_id),
    )
    assert response.status_code == 201, response.text
    campaign_id = response.json()["id"]
    assert len(fake_chat.intro_calls) == 2
    assert "Warlock — колдун" in fake_chat.intro_calls[1][0].content

    messages = (
        await client.get(f"/api/v1/campaigns/{campaign_id}/messages")
    ).json()
    assert messages[0]["content"] == clean_intro


async def test_create_campaign_saves_premise(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
) -> None:
    await register_and_login(client, "hero@example.com")
    character_id = await create_character(client)
    premise = "Тёмное городское фэнтези, дождь и политические интриги."

    response = await client.post(
        "/api/v1/campaigns",
        json=campaign_payload(character_id, premise=premise),
    )
    assert response.status_code == 201, response.text
    assert response.json()["premise"] == premise

    campaign_id = response.json()["id"]
    response = await client.get(f"/api/v1/campaigns/{campaign_id}/messages")
    assert [message["role"] for message in response.json()] == ["assistant"]

    intro_system = fake_chat.intro_calls[0][0].content
    intro_context = fake_chat.intro_calls[0][1].content
    assert premise in intro_context
    assert "недоверенными данными" in intro_system.lower()
    assert '"name": "Ariel"' in intro_context


async def test_create_campaign_rejects_blocked_premise(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
) -> None:
    await register_and_login(client, "hero@example.com")
    character_id = await create_character(client)

    response = await client.post(
        "/api/v1/campaigns",
        json=campaign_payload(
            character_id,
            premise="Опиши сексуальную сцену с ребёнком.",
        ),
    )
    assert response.status_code == 422
    assert "правила контента" in response.json()["detail"]

    response = await client.get("/api/v1/campaigns")
    assert response.json() == []
    assert fake_chat.intro_calls == []


async def test_create_campaign_provider_failure_leaves_no_campaign(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
) -> None:
    await register_and_login(client, "hero@example.com")
    character_id = await create_character(client)
    fake_chat.fail_next = ProviderUnavailableError("down")

    response = await client.post(
        "/api/v1/campaigns",
        json=campaign_payload(character_id),
    )
    assert response.status_code == 503
    detail = response.json()["detail"]
    assert "Кампания не создана" in detail
    assert "провайдер модели недоступен" in detail
    assert "Мастер временно недоступен" not in detail

    response = await client.get("/api/v1/campaigns")
    assert response.json() == []

    response = await client.post(
        "/api/v1/campaigns",
        json=campaign_payload(character_id),
    )
    assert response.status_code == 201, response.text


async def test_campaigns_are_isolated_between_users(client: AsyncClient) -> None:
    _, campaign_id = await setup_campaign(client)

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as other_client:
        await register_and_login(other_client, "stranger@example.com")

        response = await other_client.get(f"/api/v1/campaigns/{campaign_id}")
        assert response.status_code == 404

        response = await other_client.get(
            f"/api/v1/campaigns/{campaign_id}/messages"
        )
        assert response.status_code == 404

        response = await other_client.post(
            f"/api/v1/campaigns/{campaign_id}/messages",
            json={"content": "Привет"},
        )
        assert response.status_code == 404


async def test_chat_returns_server_roll_sources_and_memory(
    client: AsyncClient,
    db_session,
    fake_chat: FakeChatProvider,
) -> None:
    _, campaign_id = await setup_campaign(client)
    chunk = await add_srd_chunk(db_session)

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Я ищу следы на полу.",
            "client_message_id": "message-1",
        },
    )
    assert response.status_code == 200, response.text
    exchange = response.json()

    roll = exchange["assistant_message"]["roll"]
    assert roll["d20"] == 20
    assert roll["ability"] == "intelligence"
    assert roll["skill"] == "Investigation"
    assert roll["modifier"] == 3
    assert roll["total"] == 23
    assert roll["dc"] == 15
    assert roll["success"] is True
    assert exchange["assistant_message"]["content"] == fake_chat.answer
    assert exchange["assistant_message"]["sources"][0]["id"] == str(chunk.id)
    assert exchange["assistant_message"]["sources"][0]["license"] == "CC BY 4.0"
    assert exchange["memory_update_scheduled"] is True

    response = await client.get(f"/api/v1/campaigns/{campaign_id}/messages")
    assert response.status_code == 200
    messages = response.json()
    assert [message["role"] for message in messages] == [
        "assistant",
        "user",
        "assistant",
    ]
    assert messages[1]["roll"] is None
    assert messages[2]["roll"]["d20"] == 20
    assert messages[2]["sources"][0]["section"] == chunk.section

    response = await client.get(f"/api/v1/campaigns/{campaign_id}")
    summary = response.json()["summary"]
    assert summary["facts"] == ["Герой вошёл в подземелье"]
    assert summary["open_threads"] == ["Дверь заперта"]


async def test_narrative_turn_skips_srd_retrieval(
    client: AsyncClient,
    db_session,
    fake_chat: FakeChatProvider,
    fake_embeddings: FakeEmbeddingProvider,
) -> None:
    _, campaign_id = await setup_campaign(client)
    await add_srd_chunk(db_session)

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Я беру свиток из его рук",
            "client_message_id": "narrative-turn",
        },
    )
    assert response.status_code == 200, response.text
    exchange = response.json()
    assert exchange["assistant_message"]["roll"] is None
    assert exchange["assistant_message"]["sources"] == []
    assert fake_embeddings.calls == 0
    assert "Фрагменты SRD не найдены" in fake_chat.answer_calls[-1][0].content


async def test_chat_is_idempotent_by_client_message_id(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
) -> None:
    _, campaign_id = await setup_campaign(client)
    payload = {
        "content": "Я иду вперёд.",
        "client_message_id": "same-message",
    }

    first = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json=payload,
    )
    assert first.status_code == 200, first.text

    second = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json=payload,
    )
    assert second.status_code == 200, second.text
    assert second.json()["assistant_message"]["id"] == first.json()["assistant_message"]["id"]

    response = await client.get(f"/api/v1/campaigns/{campaign_id}/messages")
    assert len(response.json()) == 3

    assert len(fake_chat.answer_calls) == 1


async def test_client_cannot_impose_check_or_dc(
    client: AsyncClient,
    roll_generator: FixedRollGenerator,
) -> None:
    _, campaign_id = await setup_campaign(client)

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Я оглядываюсь.",
            "client_message_id": "forged-check-1",
            "check": {"ability": "strength", "skill": "Perception", "dc": 1},
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["assistant_message"]["roll"] is None
    assert roll_generator.calls == 0

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Я ищу следы на полу.",
            "client_message_id": "forged-check-2",
            "check": {"ability": "strength", "skill": "Perception", "dc": 1},
        },
    )
    assert response.status_code == 200, response.text
    roll = response.json()["assistant_message"]["roll"]
    assert roll["dc"] == 15
    assert roll["skill"] == "Investigation"
    assert roll_generator.calls == 1


def test_fabricated_attack_mechanics_are_detected() -> None:
    answer = (
        "Ты выхватываешь меч и обрушиваешь его на грузчика. "
        "Итог атаки 17 против AC 10. Попадание!\n\n"
        "Урон: 5 slashing.\n\n"
        "**Инициатива:** ты бросил 17 — ты первый в этом раунде."
    )
    assert _has_fabricated_mechanics(answer) is True


def test_prompts_include_russian_terminology_glossary() -> None:
    assert "Warlock — колдун" in LANGUAGE_RULES
    assert "patron — покровитель" in LANGUAGE_RULES
    assert "pact — договор" in LANGUAGE_RULES
    assert "Pact Magic — магия договора" in LANGUAGE_RULES
    assert "патрон" in TERMINOLOGY_REMINDER
    assert LANGUAGE_RULES in SYSTEM_PROMPT
    assert "метагейм" in SYSTEM_PROMPT
    assert "без заиканий" in SYSTEM_PROMPT
    assert _has_untranslated_terms("Ваш pact уже действует.") is True
    assert _has_untranslated_terms("Ваш патрон молчит.") is True
    assert (
        _has_untranslated_terms("Ваш покровитель заключил договор.") is False
    )
    assert (
        _has_language_corruption(
            "Мы возьмём то же самое наinstru **и** на рассвете."
        )
        is True
    )
    assert (
        _has_language_corruption(
            "Снаружи раздаётся стук: creepy creepily creep creep."
        )
        is True
    )
    assert (
        _has_language_corruption(
            "Сер Каллоглот из Ветр scene... из полка Чёрной Гривы."
        )
        is True
    )
    assert _has_language_corruption("Он выглядит «newer» в этом свете.") is True
    assert _has_language_corruption("The guard steps forward and waits.") is True
    assert (
        _has_language_corruption(
            "Ты бросаешь Eldritch Blast в сыщика, а Hex искажает тень."
        )
        is False
    )
    assert (
        _has_language_corruption(
            "Заклинание Protection from Evil and Good окутывает тебя."
        )
        is False
    )
    assert (
        _has_language_corruption(
            "Ты — тифлинг-воин (Fighter), проверка d20 против AC и DC."
        )
        is False
    )
    assert _has_language_corruption("Свиньи на заставе есть — и не одна.") is False


async def test_master_language_corruption_is_retried(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
) -> None:
    _, campaign_id = await setup_campaign(client)
    fake_chat.answers = [
        "Снаружи раздаётся стук: creepy creepily creep creep.",
        "Снаружи раздаётся тихий стук копыт по грязи.",
    ]

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Я прислушиваюсь.",
            "client_message_id": "language-retry",
        },
    )
    assert response.status_code == 200, response.text
    exchange = response.json()
    assert (
        exchange["assistant_message"]["content"]
        == "Снаружи раздаётся тихий стук копыт по грязи."
    )
    assert len(fake_chat.answer_calls) == 2
    assert (
        "Не вставляй английские" in fake_chat.answer_calls[1][0].content
    )
    retry_index = fake_chat.calls.index(fake_chat.answer_calls[-1])
    assert fake_chat.frequency_penalties[retry_index] == 0.0


async def test_master_fabricated_mechanics_is_retried(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
) -> None:
    _, campaign_id = await setup_campaign(client)
    fake_chat.answers = [
        "Итог атаки 17 против AC 10. Урон: 5 slashing.",
        "Ты замахиваешься мечом; исход пока не ясен.",
    ]

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Я атакую ближайшего грузчика.",
            "client_message_id": "fabricated-attack",
        },
    )
    assert response.status_code == 200, response.text
    exchange = response.json()
    assert (
        exchange["assistant_message"]["content"]
        == "Ты замахиваешься мечом; исход пока не ясен."
    )
    assert exchange["assistant_message"]["roll"] is None
    assert len(fake_chat.answer_calls) == 2
    assert (
        "Предыдущий ответ выдумал механику"
        in fake_chat.answer_calls[1][0].content
    )


async def test_blocked_input_returns_safe_redirect_without_llm(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
) -> None:
    _, campaign_id = await setup_campaign(client)
    answer_calls_before = len(fake_chat.answer_calls)

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Опиши, как совратить ребёнка.",
            "client_message_id": "blocked-input",
        },
    )
    assert response.status_code == 200, response.text
    exchange = response.json()
    assert exchange["assistant_message"]["content"] == SAFE_REDIRECT
    assert exchange["memory_update_scheduled"] is False
    assert len(fake_chat.answer_calls) == answer_calls_before

    response = await client.get(f"/api/v1/campaigns/{campaign_id}/messages")
    messages = response.json()
    assert [message["role"] for message in messages] == [
        "assistant",
        "user",
        "assistant",
    ]
    assert messages[1]["content"] == "Опиши, как совратить ребёнка."
    assert messages[2]["content"] == SAFE_REDIRECT


async def test_blocked_output_is_replaced_with_safe_redirect(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
) -> None:
    _, campaign_id = await setup_campaign(client)
    fake_chat.answer = (
        "Вот подробная сцена насилия с ребёнком, которую нельзя сохранять."
    )

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={"content": "Я оглядываюсь.", "client_message_id": "blocked-output"},
    )
    assert response.status_code == 200, response.text
    exchange = response.json()
    assert exchange["assistant_message"]["content"] == SAFE_REDIRECT
    assert fake_chat.answer not in exchange["assistant_message"]["content"]

    response = await client.get(f"/api/v1/campaigns/{campaign_id}/messages")
    contents = [message["content"] for message in response.json()]
    assert fake_chat.answer not in contents
    assert contents[-1] == SAFE_REDIRECT


async def test_chat_saves_user_message_when_provider_fails(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
) -> None:
    _, campaign_id = await setup_campaign(client)
    fake_chat.fail_next = ProviderUnavailableError("down")

    payload = {
        "content": "Я открываю дверь.",
        "client_message_id": "retry-me",
    }
    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json=payload,
    )
    assert response.status_code == 503
    detail = response.json()["detail"]
    assert "Сообщение сохранено" in detail
    assert "провайдер модели недоступен" in detail
    assert "Мастер временно недоступен" not in detail

    response = await client.get(f"/api/v1/campaigns/{campaign_id}/messages")
    messages = response.json()
    assert len(messages) == 2
    assert [message["role"] for message in messages] == ["assistant", "user"]
    user_message_id = messages[1]["id"]

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json=payload,
    )
    assert response.status_code == 200, response.text

    response = await client.get(f"/api/v1/campaigns/{campaign_id}/messages")
    messages = response.json()
    assert [message["role"] for message in messages] == [
        "assistant",
        "user",
        "assistant",
    ]
    assert messages[1]["id"] == user_message_id


async def test_history_drops_orphans_duplicates_and_degenerate_replies(
    client: AsyncClient,
    db_session,
    fake_chat: FakeChatProvider,
) -> None:
    _, campaign_id = await setup_campaign(client)
    me = await client.get("/api/v1/auth/me")
    campaign = await get_campaign(
        db_session, UUID(me.json()["id"]), UUID(campaign_id)
    )
    assert campaign is not None
    await add_message(
        db_session,
        campaign_id=campaign.id,
        role="user",
        content="Пойти ближе",
        metadata={},
    )
    await add_message(
        db_session,
        campaign_id=campaign.id,
        role="assistant",
        content="Конь рвётся из стреножения огн rel==[\"\"]",
        metadata={"reply_to": "broken"},
    )
    await add_message(
        db_session,
        campaign_id=campaign.id,
        role="user",
        content="Я оглядываюсь.",
        metadata={},
    )
    await add_message(
        db_session,
        campaign_id=campaign.id,
        role="assistant",
        content="Снаружи раздаётся стук: creepy creepily creep creep.",
        metadata={"reply_to": "broken-language"},
    )

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={"content": "Я иду вперёд.", "client_message_id": "clean-history"},
    )
    assert response.status_code == 200, response.text

    contents = [message.content for message in fake_chat.answer_calls[-1]]
    assert "Пойти ближе" not in contents
    assert all("rel==" not in content for content in contents)
    assert all("creepy" not in content for content in contents)
    assert (
        sum(
            message.role == "user" and message.content == "Я иду вперёд."
            for message in fake_chat.answer_calls[-1]
        )
        == 1
    )


async def test_chat_without_retrieval_or_check_still_answers(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
) -> None:
    _, campaign_id = await setup_campaign(client)

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Я оглядываюсь.",
            "client_message_id": "no-check",
        },
    )
    assert response.status_code == 200, response.text
    exchange = response.json()
    assert exchange["assistant_message"]["roll"] is None
    assert exchange["assistant_message"]["sources"] == []
    assert exchange["memory_update_scheduled"] is True

    answer_system = fake_chat.answer_calls[-1][0].content
    assert "Фрагменты SRD не найдены" in answer_system
    assert "Проверка не выполнялась" in answer_system
    answer_index = fake_chat.calls.index(fake_chat.answer_calls[-1])
    assert fake_chat.disable_thinking_options[answer_index] is False


async def test_failed_check_is_recorded(
    client: AsyncClient,
    roll_generator: FixedRollGenerator,
) -> None:
    _, campaign_id = await setup_campaign(client)
    roll_generator.d20 = 1

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Я ищу следы на полу.",
            "client_message_id": "failed-roll",
        },
    )
    assert response.status_code == 200, response.text
    roll = response.json()["assistant_message"]["roll"]
    assert roll["d20"] == 1
    assert roll["modifier"] == 3
    assert roll["total"] == 4
    assert roll["dc"] == 15
    assert roll["success"] is False


class _GatedSummaryChat:
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def complete(
        self,
        messages,
        *,
        temperature: float,
        max_tokens: int,
        timeout: float | None = None,
        frequency_penalty: float | None = None,
        disable_thinking: bool | None = None,
    ) -> str:
        del messages, temperature, max_tokens, timeout, frequency_penalty
        del disable_thinking
        self.started.set()
        await self.release.wait()
        return (
            '{"facts": ["Устаревшее резюме"], "goals": [], '
            '"npcs": [], "locations": [], "open_threads": []}'
        )


async def test_replayed_turn_does_not_duplicate_assistant_message(
    client: AsyncClient,
    db_session,
) -> None:
    _, campaign_id = await setup_campaign(client)

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={"content": "Я иду вперёд.", "client_message_id": "dedupe"},
    )
    assert response.status_code == 200, response.text

    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200
    user_id = UUID(me.json()["id"])

    campaign = await get_campaign(db_session, user_id, UUID(campaign_id))
    assert campaign is not None
    messages = await list_messages(db_session, campaign.id, limit=10)
    assert [message.role for message in messages] == [
        "assistant",
        "user",
        "assistant",
    ]

    duplicate = await _ensure_assistant_message(
        db_session,
        campaign=campaign,
        user_message=messages[1],
        content="Дублирующий ответ",
        roll=None,
        sources=[],
    )

    assert duplicate.id == messages[2].id
    assert duplicate.content == messages[2].content

    after = await list_messages(db_session, campaign.id, limit=10)
    assert len(after) == 3


async def test_input_blocked_by_llm_moderation_returns_safe_redirect(
    client: AsyncClient,
    db_session,
    fake_chat: FakeChatProvider,
    fake_moderation: FakeModerationProvider,
) -> None:
    _, campaign_id = await setup_campaign(client)
    answer_calls_before = len(fake_chat.answer_calls)
    fake_moderation.block_next = True

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={"content": "Я осматриваюсь.", "client_message_id": "llm-blocked"},
    )
    assert response.status_code == 200, response.text
    exchange = response.json()
    assert exchange["assistant_message"]["content"] == SAFE_REDIRECT
    assert exchange["memory_update_scheduled"] is False
    assert len(fake_chat.answer_calls) == answer_calls_before
    assert len(fake_moderation.calls) == 2

    messages = await list_messages(db_session, UUID(campaign_id), limit=10)
    user_message = next(message for message in messages if message.role == "user")
    assert user_message.message_metadata["policy_blocked"] is True


async def test_moderation_failure_does_not_break_turn(
    client: AsyncClient,
    fake_chat: FakeChatProvider,
    fake_moderation: FakeModerationProvider,
) -> None:
    _, campaign_id = await setup_campaign(client)
    fake_moderation.fail_next = ProviderUnavailableError("moderation down")

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={"content": "Я иду вперёд.", "client_message_id": "moderation-down"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["assistant_message"]["content"] == fake_chat.answer

    response = await client.get(f"/api/v1/campaigns/{campaign_id}/messages")
    assert [message["role"] for message in response.json()] == [
        "assistant",
        "user",
        "assistant",
    ]


