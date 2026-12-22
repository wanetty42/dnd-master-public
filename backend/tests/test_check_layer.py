from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import select

from app.models import CampaignSceneState
from app.rules.checks import (
    DIFFICULTY_CLASSES,
    CheckDecision,
    decide_check,
    normalize_scene_state,
)
from app.rules.intent import TurnIntent, detect_turn_intent
from app.services.campaigns import list_messages
from app.services.dice import resolve_check, resolve_contest
from app.services.game_master_prompt import _format_roll
from app.services.scene_state import (
    apply_turn_scene_effects,
    default_scene_state,
)
from tests.fakes import FixedRollGenerator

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


def make_character(
    *,
    level: int = 1,
    data: dict | None = None,
    **scores: int,
) -> SimpleNamespace:
    values = {
        "level": level,
        "strength": 12,
        "dexterity": 12,
        "constitution": 12,
        "intelligence": 12,
        "wisdom": 12,
        "charisma": 12,
        "data": data or {},
    }
    values.update(scores)
    return SimpleNamespace(**values)


async def register_and_login(client, email: str = "hero@example.com") -> None:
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


async def setup_campaign(client) -> tuple[str, str]:
    await register_and_login(client)
    response = await client.post("/api/v1/characters", json=character_payload())
    assert response.status_code == 201, response.text
    character_id = response.json()["id"]
    response = await client.post(
        "/api/v1/campaigns",
        json={"name": "Lost Mine", "character_id": character_id},
    )
    assert response.status_code == 201, response.text
    return character_id, response.json()["id"]


async def get_scene_row(db_session, campaign_id: str) -> CampaignSceneState:
    row = await db_session.scalar(
        select(CampaignSceneState).where(
            CampaignSceneState.campaign_id == UUID(str(campaign_id))
        )
    )
    assert row is not None
    return row


async def set_scene(db_session, campaign_id: str, state: dict) -> None:
    row = await get_scene_row(db_session, campaign_id)
    row.state = state
    await db_session.commit()


def test_difficulty_classes_match_srd() -> None:
    assert DIFFICULTY_CLASSES == {
        "very_easy": 5,
        "easy": 10,
        "medium": 15,
        "hard": 20,
        "very_hard": 25,
    }


def test_no_global_default_dc_constant() -> None:
    import app.rules.intent as intent_module

    assert not hasattr(intent_module, "SEARCH_DC")
    assert "default_difficulty" not in default_scene_state()


def test_scene_override_has_priority_over_table() -> None:
    intent = TurnIntent(
        kind="check",
        ability="wisdom",
        skill="Perception",
        category="investigative",
        check_key="skill:Perception",
    )
    decision = decide_check(
        intent,
        {
            "dc_overrides": {
                "skill:Perception": {
                    "difficulty": "hard",
                    "mode": "disadvantage",
                }
            }
        },
        {},
    )
    assert decision is not None
    assert decision.dc == 20
    assert decision.difficulty == "hard"
    assert decision.dc_source == "scene"
    assert decision.mode == "disadvantage"
    assert decision.mode_source == "scene"


def test_undecided_check_returns_none_instead_of_default_dc() -> None:
    assert (
        decide_check(
            TurnIntent(kind="check", check_key="skill:UnknownSkill"),
            default_scene_state(),
            {},
        )
        is None
    )
    assert (
        decide_check(
            TurnIntent(
                kind="check",
                ability="strength",
                check_key="ability:strength",
                category="combat",
            ),
            default_scene_state(),
            {},
        )
        is None
    )


def test_hide_uses_canonical_rule_dc() -> None:
    intent = detect_turn_intent("Я прячусь.")
    decision = decide_check(intent, default_scene_state(), {})
    assert decision is not None
    assert decision.kind == "skill"
    assert decision.skill == "Stealth"
    assert decision.dc == 15
    assert decision.difficulty == "medium"
    assert decision.dc_source == "rule:hide"
    assert decision.contest == "hide"


def test_scene_state_normalization_drops_invalid_entries() -> None:
    normalized = normalize_scene_state(
        {
            "dc_overrides": {
                "skill:Perception": {"difficulty": "hard"},
                "skill:Stealth": {"dc": 99},
                "skill:Athletics": {"mode": "bogus"},
                "bad": "value",
            },
            "opposition": {
                "name": "",
                "passive_perception": 12,
                "perception_modifier": 2,
            },
            "hidden_total": "not-a-number",
        }
    )
    assert normalized == {
        "dc_overrides": {"skill:Perception": {"difficulty": "hard"}},
        "opposition": None,
        "hidden_total": None,
        "creatures": {},
        "combat": None,
    }


def test_hidden_total_is_clamped_to_dc_range() -> None:
    assert normalize_scene_state({"hidden_total": 35})["hidden_total"] == 30
    assert normalize_scene_state({"hidden_total": 2})["hidden_total"] == 5
    assert (
        normalize_scene_state({"hidden_total": "not-a-number"})["hidden_total"]
        is None
    )
    hide_decision = decide_check(
        detect_turn_intent("Я прячусь."),
        default_scene_state(),
        {},
    )
    assert hide_decision is not None
    updated = apply_turn_scene_effects(
        {"dc_overrides": {}, "opposition": None, "hidden_total": 14},
        decision=hide_decision,
        roll={"success": True, "total": 35},
    )
    assert updated["hidden_total"] == 30
    perceive_decision = decide_check(
        detect_turn_intent("Я прислушиваюсь к двери."),
        {"dc_overrides": {}, "opposition": None, "hidden_total": 35},
        {},
    )
    assert perceive_decision is not None
    assert perceive_decision.dc == 30
    assert perceive_decision.dc_source == "contest:passive"


def test_resolve_check_tool_proficiency() -> None:
    character = make_character(
        dexterity=14,
        data={
            "passive_effects": {
                "tool_proficiencies": ["Thieves' Tools"],
            }
        },
    )
    proficient = resolve_check(
        character,
        ability="dexterity",
        skill=None,
        tool="Thieves' Tools",
        dc=10,
        generator=FixedRollGenerator(d20=10),
        kind="tool",
    )
    assert proficient["kind"] == "tool"
    assert proficient["tool"] == "Thieves' Tools"
    assert proficient["modifier"] == 4
    assert proficient["proficient"] is True

    not_proficient = resolve_check(
        character,
        ability="dexterity",
        skill=None,
        tool="Herbalism Kit",
        dc=10,
        generator=FixedRollGenerator(d20=10),
        kind="tool",
    )
    assert not_proficient["modifier"] == 2
    assert not_proficient["proficient"] is False


def test_resolve_check_advantage_and_disadvantage_use_two_dice() -> None:
    character = make_character()
    generator = FixedRollGenerator(d20_sequence=[4, 18])
    roll = resolve_check(
        character,
        ability="dexterity",
        skill=None,
        dc=10,
        generator=generator,
        kind="ability",
        mode="advantage",
    )
    assert roll["dice"] == [4, 18]
    assert roll["d20"] == 18
    assert roll["mode"] == "advantage"
    assert generator.calls == 2

    generator = FixedRollGenerator(d20_sequence=[4, 18])
    roll = resolve_check(
        character,
        ability="dexterity",
        skill=None,
        dc=10,
        generator=generator,
        kind="ability",
        mode="disadvantage",
    )
    assert roll["dice"] == [4, 18]
    assert roll["d20"] == 4
    assert generator.calls == 2


def test_resolve_contest_hide_passive_and_active_opponent() -> None:
    character = make_character(dexterity=14)
    scene_state = {
        "dc_overrides": {"action:hide": {"difficulty": "easy"}},
        "opposition": {
            "name": "Страж",
            "passive_perception": 12,
            "perception_modifier": 2,
            "active": False,
        },
        "hidden_total": None,
    }
    decision = decide_check(detect_turn_intent("Я прячусь."), scene_state, {})
    assert isinstance(decision, CheckDecision)
    base_roll = resolve_check(
        character,
        ability=decision.ability,
        skill=decision.skill,
        dc=decision.dc,
        generator=FixedRollGenerator(d20=10),
        kind=decision.kind,
        label=decision.label,
        difficulty=decision.difficulty,
        dc_source=decision.dc_source,
        mode_source=decision.mode_source,
    )
    assert base_roll["dc"] == 10
    roll = resolve_contest(
        decision=decision,
        roll=base_roll,
        generator=FixedRollGenerator(),
        scene_state=scene_state,
    )
    assert roll["total"] == 12
    assert roll["success"] is False
    assert roll["contest"] == {
        "opponent": "Страж",
        "resolution": "contest:passive",
        "target": 12,
        "opponent_d20": None,
        "opponent_modifier": 2,
        "opponent_total": 12,
        "success": False,
    }

    scene_state["opposition"] = {
        "name": "Страж",
        "passive_perception": 12,
        "perception_modifier": 2,
        "active": True,
    }
    decision = decide_check(detect_turn_intent("Я прячусь."), scene_state, {})
    assert decision is not None
    generator = FixedRollGenerator(d20_sequence=[18, 15])
    base_roll = resolve_check(
        character,
        ability=decision.ability,
        skill=decision.skill,
        dc=decision.dc,
        generator=generator,
        kind=decision.kind,
        difficulty=decision.difficulty,
        dc_source=decision.dc_source,
    )
    roll = resolve_contest(
        decision=decision,
        roll=base_roll,
        generator=generator,
        scene_state=scene_state,
    )
    assert roll["total"] == 20
    assert roll["success"] is True
    assert roll["contest"]["resolution"] == "contest:active"
    assert roll["contest"]["opponent_d20"] == 15
    assert roll["contest"]["opponent_total"] == 17
    assert roll["contest"]["target"] == 17
    assert generator.calls == 2


def test_format_roll_renders_legacy_and_extended_rolls() -> None:
    legacy = {
        "kind": "skill",
        "ability": "intelligence",
        "ability_label": "Интеллект",
        "skill": "Investigation",
        "d20": 20,
        "modifier": 3,
        "proficient": False,
        "dc": 15,
        "total": 23,
        "success": True,
    }
    legacy_text = _format_roll(legacy)
    assert "d20=20" in legacy_text
    assert "сложность=15" in legacy_text

    extended = {
        **legacy,
        "kind": "skill",
        "label": "Ловкость · Скрытность",
        "difficulty": "hard",
        "dc_source": "scene",
        "mode": "disadvantage",
        "mode_source": "scene",
        "dice": [4, 18],
        "d20": 4,
        "success": False,
        "contest": {
            "opponent": "Страж",
            "resolution": "contest:active",
            "target": 17,
            "opponent_d20": 15,
            "opponent_modifier": 2,
            "opponent_total": 17,
            "success": False,
        },
    }
    text = _format_roll(extended)
    assert "Ловкость · Скрытность" in text
    assert "кости=[4, 18]" in text
    assert "режим=помеха" in text
    assert "уровень сложная" in text
    assert "Контест с Страж" in text


async def test_create_campaign_creates_default_scene_state(
    client,
    db_session,
) -> None:
    _, campaign_id = await setup_campaign(client)
    row = await get_scene_row(db_session, campaign_id)
    assert normalize_scene_state(row.state) == default_scene_state()


async def test_saving_throw_turn_uses_card_and_retrieval(
    client,
    db_session,
    fake_embeddings,
) -> None:
    _, campaign_id = await setup_campaign(client)
    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Я бросаю спасбросок ловкости.",
            "client_message_id": "save-turn",
        },
    )
    assert response.status_code == 200, response.text
    roll = response.json()["assistant_message"]["roll"]
    assert roll["kind"] == "saving_throw"
    assert roll["ability"] == "dexterity"
    assert roll["skill"] is None
    assert roll["label"] == "Спасбросок: Ловкость"
    assert roll["dc"] == 15
    assert roll["difficulty"] == "medium"
    assert roll["dc_source"] == "difficulty_table:medium"
    assert roll["mode"] == "normal"
    assert roll["dice"] == [20]
    assert fake_embeddings.calls == 1
    query = fake_embeddings.texts[0][0]
    assert "Dexterity saving throw" in query
    assert query.isascii()

    messages = await list_messages(db_session, campaign_id, limit=10)
    user_message = next(message for message in messages if message.role == "user")
    intent_meta = user_message.message_metadata["intent"]
    assert "dc" not in intent_meta
    assert "automatic" not in intent_meta
    assert intent_meta["check_key"] == "save:dexterity"


async def test_hide_contest_updates_scene_and_perception_clears_it(
    client,
    db_session,
    roll_generator,
) -> None:
    _, campaign_id = await setup_campaign(client)
    await set_scene(
        db_session,
        campaign_id,
        {
            "dc_overrides": {},
            "opposition": {
                "name": "Страж",
                "passive_perception": 12,
                "perception_modifier": 2,
                "active": False,
            },
            "hidden_total": None,
        },
    )

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Я прячусь за колонной.",
            "client_message_id": "hide-turn",
        },
    )
    assert response.status_code == 200, response.text
    roll = response.json()["assistant_message"]["roll"]
    assert roll["kind"] == "skill"
    assert roll["skill"] == "Stealth"
    assert roll["dc"] == 15
    assert roll["dc_source"] == "rule:hide"
    assert roll["total"] == 22
    assert roll["success"] is True
    assert roll["contest"] == {
        "opponent": "Страж",
        "resolution": "contest:passive",
        "target": 12,
        "opponent_d20": None,
        "opponent_modifier": 2,
        "opponent_total": 12,
        "success": True,
    }
    row = await get_scene_row(db_session, campaign_id)
    assert row.state["hidden_total"] == 22

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Я прислушиваюсь к двери.",
            "client_message_id": "search-fail",
        },
    )
    assert response.status_code == 200, response.text
    roll = response.json()["assistant_message"]["roll"]
    assert roll["dc"] == 22
    assert roll["dc_source"] == "contest:passive"
    assert roll["total"] == 20
    assert roll["success"] is False
    assert roll["contest"]["target"] == 22
    assert roll["contest"]["opponent"] == "Страж"
    row = await get_scene_row(db_session, campaign_id)
    assert row.state["hidden_total"] == 22

    await set_scene(
        db_session,
        campaign_id,
        {
            "dc_overrides": {},
            "opposition": {
                "name": "Страж",
                "passive_perception": 12,
                "perception_modifier": 2,
                "active": False,
            },
            "hidden_total": 15,
        },
    )
    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Я прислушиваюсь к двери.",
            "client_message_id": "search-success",
        },
    )
    assert response.status_code == 200, response.text
    roll = response.json()["assistant_message"]["roll"]
    assert roll["dc"] == 15
    assert roll["total"] == 20
    assert roll["success"] is True
    assert roll["contest"]["success"] is True
    row = await get_scene_row(db_session, campaign_id)
    assert row.state["hidden_total"] is None


async def test_replay_does_not_reroll_or_reapply_scene(
    client,
    db_session,
    roll_generator,
    fake_chat,
) -> None:
    _, campaign_id = await setup_campaign(client)
    await set_scene(
        db_session,
        campaign_id,
        {
            "dc_overrides": {},
            "opposition": {
                "name": "Страж",
                "passive_perception": 12,
                "perception_modifier": 2,
                "active": False,
            },
            "hidden_total": None,
        },
    )
    payload = {
        "content": "Я прячусь за колонной.",
        "client_message_id": "hide-replay",
    }
    first = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json=payload,
    )
    assert first.status_code == 200, first.text
    assert roll_generator.calls == 1
    row = await get_scene_row(db_session, campaign_id)
    assert row.state["hidden_total"] == 22

    row.state = {
        "dc_overrides": {},
        "opposition": row.state["opposition"],
        "hidden_total": 5,
    }
    await db_session.commit()
    answer_calls_before = len(fake_chat.answer_calls)

    second = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json=payload,
    )
    assert second.status_code == 200, second.text
    assert second.json()["assistant_message"]["id"] == (
        first.json()["assistant_message"]["id"]
    )
    assert roll_generator.calls == 1
    assert len(fake_chat.answer_calls) == answer_calls_before
    row = await get_scene_row(db_session, campaign_id)
    assert row.state["hidden_total"] == 5


async def test_deferred_combat_and_ambiguous_turns_do_not_roll(
    client,
    db_session,
    roll_generator,
    fake_chat,
) -> None:
    _, campaign_id = await setup_campaign(client)

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Я атакую ближайшего грузчика.",
            "client_message_id": "combat-deferred",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["assistant_message"]["roll"] is None
    assert roll_generator.calls == 0
    system_prompt = fake_chat.answer_calls[-1][0].content
    assert "результат не определён" in system_prompt
    assert "боевой или магической" in system_prompt
    assert '"passive_skills"' in fake_chat.answer_calls[-1][1].content

    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Я ищу.",
            "client_message_id": "ambiguous-turn",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["assistant_message"]["roll"] is None
    assert roll_generator.calls == 0
    system_prompt = fake_chat.answer_calls[-1][0].content
    assert "уточняющий вопрос" in system_prompt
    assert "не уточнено" in system_prompt

    row = await get_scene_row(db_session, campaign_id)
    assert normalize_scene_state(row.state) == default_scene_state()


def test_condition_disadvantage_and_cancellation() -> None:
    intent = TurnIntent(
        kind="check",
        ability="strength",
        skill="Athletics",
        category="physical",
        check_key="skill:Athletics",
    )
    poisoned = {"disadvantage_on": ["ability_checks", "attack_roll"]}
    decision = decide_check(
        intent,
        default_scene_state(),
        {},
        condition_flags=poisoned,
    )
    assert decision is not None
    assert decision.mode == "disadvantage"
    assert decision.mode_source == "condition"

    scene_advantage = {
        "dc_overrides": {"skill:Athletics": {"mode": "advantage"}}
    }
    cancelled = decide_check(
        intent,
        scene_advantage,
        {},
        condition_flags=poisoned,
    )
    assert cancelled is not None
    assert cancelled.mode == "normal"
    assert cancelled.mode_source == "cancelled"

    invisible = {"advantage_on": ["attack_roll"]}
    untouched = decide_check(
        intent,
        default_scene_state(),
        {},
        condition_flags=invisible,
    )
    assert untouched is not None
    assert untouched.mode == "normal"
    assert untouched.mode_source is None


def test_decide_check_auto_fail_from_conditions() -> None:
    save_intent = TurnIntent(
        kind="check",
        ability="strength",
        category="physical",
        check_key="save:strength",
    )
    paralyzed = {"auto_fail": ["str_saves", "dex_saves"]}
    decision = decide_check(
        save_intent,
        default_scene_state(),
        {},
        condition_flags=paralyzed,
    )
    assert decision is not None
    assert decision.auto_fail is True

    perception_intent = TurnIntent(
        kind="check",
        ability="wisdom",
        skill="Perception",
        category="investigative",
        check_key="skill:Perception",
    )
    blinded = {"auto_fail": ["sight_checks"]}
    perception = decide_check(
        perception_intent,
        default_scene_state(),
        {},
        condition_flags=blinded,
    )
    assert perception is not None
    assert perception.auto_fail is True

    clean = decide_check(
        perception_intent,
        default_scene_state(),
        {},
    )
    assert clean is not None
    assert clean.auto_fail is False


def _save_intent(ability: str) -> TurnIntent:
    from app.rules.intent import ABILITY_CATEGORIES

    return TurnIntent(
        kind="check",
        ability=ability,
        category=ABILITY_CATEGORIES[ability],
        check_key=f"save:{ability}",
    )


