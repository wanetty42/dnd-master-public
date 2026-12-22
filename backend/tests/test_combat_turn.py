from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from httpx import AsyncClient
from sqlalchemy import select

from app.models import (
    CampaignMessage,
    CampaignSceneState,
    CatalogItem,
    Character,
    CharacterCondition,
)
from app.rules.combat_events import DamageRoll
from app.scripts.import_catalog import load_catalog
from app.scripts.import_monsters import load_monsters
from app.scripts.parse_catalog import CatalogRow
from app.scripts.parse_monsters import MONSTERS_FILE, load_monsters_file
from app.services.combat import (
    _apply_character_damage,
    _monster_save_action,
)
from app.services.game_master_checks import _has_fabricated_mechanics
from tests.fakes import FixedRollGenerator

PASSWORD = "correct horse battery staple"


def character_payload(**overrides: object) -> dict:
    payload: dict = {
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
    payload.update(overrides)
    return payload


def warlock_payload(**overrides: object) -> dict:
    payload: dict = {
        "name": "Corwin",
        "level": 1,
        "species": "Elf",
        "character_class": "Warlock",
        "background": "Sage",
        "ability_score_method": "manual",
        "background_ability_bonus": {"constitution": 2, "intelligence": 1},
        "strength": 8,
        "dexterity": 14,
        "constitution": 12,
        "intelligence": 10,
        "wisdom": 10,
        "charisma": 16,
        "data": {},
    }
    payload.update(overrides)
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


async def setup_campaign(
    client: AsyncClient,
    email: str = "combat@example.com",
    **payload_overrides: object,
) -> tuple[str, str]:
    await register_and_login(client, email)
    response = await client.post(
        "/api/v1/characters", json=character_payload(**payload_overrides)
    )
    assert response.status_code == 201, response.text
    character_id = response.json()["id"]
    response = await client.post(
        "/api/v1/campaigns",
        json={"name": "Lost Mine", "character_id": character_id},
    )
    assert response.status_code == 201, response.text
    return character_id, response.json()["id"]


async def setup_warlock_campaign(
    client: AsyncClient,
    email: str,
    **payload_overrides: object,
) -> tuple[str, str]:
    await register_and_login(client, email)
    response = await client.post(
        "/api/v1/characters", json=warlock_payload(**payload_overrides)
    )
    assert response.status_code == 201, response.text
    character_id = response.json()["id"]
    response = await client.post(
        "/api/v1/campaigns",
        json={"name": "Pact Hollow", "character_id": character_id},
    )
    assert response.status_code == 201, response.text
    return character_id, response.json()["id"]


async def seed_monsters(db_session) -> None:
    await load_monsters(db_session, load_monsters_file(MONSTERS_FILE))


async def add_sheet_attack(
    client: AsyncClient,
    character_id: str,
    *,
    name: str,
    attack_bonus: int,
    damage: str,
) -> None:
    response = await client.patch(
        f"/api/v1/characters/{character_id}/sheet",
        json={
            "attacks": [
                {"name": name, "attack_bonus": attack_bonus, "damage": damage}
            ]
        },
    )
    assert response.status_code == 200, response.text


async def add_sheet_inventory(
    client: AsyncClient,
    character_id: str,
    *,
    name: str,
    catalog_item_id: str,
    quantity: int = 1,
) -> None:
    response = await client.patch(
        f"/api/v1/characters/{character_id}/sheet",
        json={
            "inventory": [
                {
                    "name": name,
                    "quantity": quantity,
                    "catalog_item_id": catalog_item_id,
                }
            ]
        },
    )
    assert response.status_code == 200, response.text


async def load_catalog_rows(
    db_session,
    rows: list[CatalogRow],
) -> dict[str, CatalogItem]:
    await load_catalog(db_session, rows)
    items: dict[str, CatalogItem] = {}
    for row in rows:
        item = await db_session.scalar(
            select(CatalogItem).where(CatalogItem.name == row.name)
        )
        assert item is not None
        items[row.name] = item
    return items


async def add_sheet_spell(
    client: AsyncClient,
    character_id: str,
    *,
    name: str,
    level: int,
    catalog_item_id: str,
) -> None:
    response = await client.patch(
        f"/api/v1/characters/{character_id}/sheet",
        json={
            "spells": [
                {
                    "name": name,
                    "level": level,
                    "catalog_item_id": catalog_item_id,
                }
            ]
        },
    )
    assert response.status_code == 200, response.text


def burning_hands_row() -> CatalogRow:
    return CatalogRow(
        category="spell",
        name="Burning Hands",
        level=1,
        school="Evocation",
        properties={
            "requires_attack_roll": False,
            "attack_type": None,
            "saving_throw": "dexterity",
            "save_effect": "half",
            "damage": "3d6 Fire",
            "damage_structured": {
                "dice": "3d6",
                "type": "Fire",
                "upcast_dice_per_slot": {"dice": "1d6", "above_level": 1},
            },
        },
    )


def cure_wounds_row() -> CatalogRow:
    return CatalogRow(
        category="spell",
        name="Cure Wounds",
        level=1,
        school="Abjuration",
        properties={
            "healing_structured": {
                "dice": "2d8",
                "upcast_dice_per_slot": {"dice": "2d8", "above_level": 1},
            },
        },
    )


def fire_bolt_scaled_row() -> CatalogRow:
    return CatalogRow(
        category="spell",
        name="Fire Bolt",
        level=0,
        school="Evocation",
        properties={
            "requires_attack_roll": True,
            "attack_type": "ranged",
            "damage": "1d10 Fire",
            "damage_structured": {
                "dice": "1d10",
                "type": "Fire",
                "cantrip_scaling": [
                    {"level": 5, "dice": "2d10"},
                    {"level": 11, "dice": "3d10"},
                    {"level": 17, "dice": "4d10"},
                ],
            },
        },
    )


async def get_character_row(db_session, character_id: str) -> Character:
    row = await db_session.get(Character, UUID(str(character_id)))
    assert row is not None
    return row


async def get_scene(db_session, campaign_id: str) -> dict:
    row = await db_session.scalar(
        select(CampaignSceneState).where(
            CampaignSceneState.campaign_id == UUID(str(campaign_id))
        )
    )
    assert row is not None
    return row.state


async def set_scene(db_session, campaign_id: str, state: dict) -> None:
    row = await db_session.scalar(
        select(CampaignSceneState).where(
            CampaignSceneState.campaign_id == UUID(str(campaign_id))
        )
    )
    assert row is not None
    row.state = state
    await db_session.commit()


async def last_user_message(db_session, campaign_id: str) -> CampaignMessage:
    row = await db_session.scalar(
        select(CampaignMessage)
        .where(
            CampaignMessage.campaign_id == UUID(str(campaign_id)),
            CampaignMessage.role == "user",
        )
        .order_by(CampaignMessage.sequence.desc())
    )
    assert row is not None
    return row


async def send_turn(
    client: AsyncClient,
    campaign_id: str,
    content: str,
    client_message_id: str | None = None,
) -> dict:
    payload: dict = {"content": content}
    if client_message_id is not None:
        payload["client_message_id"] = client_message_id
    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json=payload,
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_weapon_attack_runs_full_combat_round(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(client)
    await add_sheet_attack(
        client,
        character_id,
        name="Кинжал",
        attack_bonus=5,
        damage="1d4+3 Piercing",
    )
    roll_generator.d20_sequence = [14, 16, 12, 18]
    roll_generator.die_sequence = [1, 3]

    exchange = await send_turn(
        client, campaign_id, "Я атакую гоблина кинжалом."
    )

    combat = exchange["user_message"]["combat"]
    assert combat is not None
    assert combat["round"] == 1
    assert "combat_over" not in combat
    assert combat["initiative"] == [
        {"combatant": "Гоблин", "bonus": 2, "d20": 16, "total": 18},
        {"combatant": "Ariel", "bonus": 2, "d20": 14, "total": 16},
    ]
    monster_attack, damage_one, attack, goblin_damage = combat["events"]
    assert monster_attack["type"] == "monster_attack"
    assert monster_attack["attacker"] == "Гоблин"
    assert monster_attack["action"] == "Scimitar"
    assert monster_attack["target"] == "Ariel"
    assert monster_attack["attack_bonus"] == 4
    assert monster_attack["d20"] == 12
    assert monster_attack["dice"] == [12]
    assert monster_attack["mode"] == "normal"
    assert monster_attack["target_ac"] == 12
    assert monster_attack["hit"] is True
    assert monster_attack["critical"] is False
    assert monster_attack["attack_total"] == 16
    assert monster_attack["damage"] == [
        {"dice": "1d6+2", "amount": 3, "type": "Slashing", "critical": False},
    ]
    assert damage_one["type"] == "damage"
    assert damage_one["target"] == "Ariel"
    assert damage_one["hp_before"] == 7
    assert damage_one["hp_after"] == 4
    assert attack["type"] == "attack"
    assert attack["attacker"] == "Ariel"
    assert attack["target"] == "Гоблин"
    assert attack["attack_bonus"] == 5
    assert attack["d20"] == 18
    assert attack["attack_total"] == 23
    assert attack["target_ac"] == 15
    assert attack["hit"] is True
    assert attack["damage"] == [
        {"dice": "1d4+3", "amount": 6, "type": "Piercing", "critical": False}
    ]
    assert goblin_damage["hp_before"] == 10
    assert goblin_damage["hp_after"] == 4
    assert goblin_damage["dead"] is False

    character = await get_character_row(db_session, character_id)
    assert character.current_hp == 4

    state = await get_scene(db_session, campaign_id)
    creatures = state["creatures"]
    assert len(creatures) == 1
    creature = next(iter(creatures.values()))
    assert creature["name"] == "Гоблин"
    assert creature["hp"] == 4
    assert not creature.get("dead")
    assert state["combat"]["round"] == 2
    assert [entry["name"] for entry in state["combat"]["order"]] == [
        "Гоблин",
        "Ariel",
    ]

    roll_generator.d20_sequence = [5, 15]
    roll_generator.die_sequence = [4]

    second = await send_turn(
        client, campaign_id, "Снова атакую гоблина кинжалом."
    )
    second_combat = second["user_message"]["combat"]
    assert second_combat["round"] == 2
    assert second_combat["combat_over"] is True
    assert second_combat["initiative"] == []
    miss, final_attack, final_damage = second_combat["events"]
    assert miss["type"] == "monster_attack"
    assert miss["hit"] is False
    assert final_attack["type"] == "attack"
    assert final_attack["d20"] == 15
    assert final_attack["attack_total"] == 20
    assert final_damage["hp_after"] == 0
    assert final_damage["dead"] is True

    character = await get_character_row(db_session, character_id)
    assert character.current_hp == 4
    state = await get_scene(db_session, campaign_id)
    assert state["creatures"] == {}
    assert state["combat"] is None


async def test_attack_with_unknown_target_defers(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    _, campaign_id = await setup_campaign(client, "defer@example.com")

    exchange = await send_turn(
        client, campaign_id, "Я атакую ближайшего грузчика."
    )
    assert exchange["user_message"]["combat"] is None
    assert exchange["user_message"]["roll"] is None
    assert roll_generator.calls == 0


async def test_fire_bolt_cast_against_goblin(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(
        client, "firebolt@example.com"
    )
    fire_bolt = CatalogRow(
        category="spell",
        name="Fire Bolt",
        level=0,
        school="Evocation",
        properties={
            "requires_attack_roll": True,
            "attack_type": "ranged",
            "damage": "1d10 Fire",
            "damage_structured": {"dice": "1d10", "type": "Fire"},
        },
    )
    await load_catalog(db_session, [fire_bolt])
    catalog_item = await db_session.scalar(
        select(CatalogItem).where(CatalogItem.name == "Fire Bolt")
    )
    assert catalog_item is not None
    response = await client.patch(
        f"/api/v1/characters/{character_id}/sheet",
        json={
            "spells": [
                {
                    "name": "Fire Bolt",
                    "level": 0,
                    "catalog_item_id": str(catalog_item.id),
                }
            ]
        },
    )
    assert response.status_code == 200, response.text

    roll_generator.d20_sequence = [14, 16, 2, 18]
    roll_generator.die_sequence = [7]

    exchange = await send_turn(
        client, campaign_id, "Кастую огненный снаряд в гоблина."
    )
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    assert combat["round"] == 1
    monster_attack, attack_event, damage_event = combat["events"]
    assert monster_attack["type"] == "monster_attack"
    assert monster_attack["attacker"] == "Гоблин"
    assert monster_attack["hit"] is False
    assert monster_attack["damage"] == []
    assert attack_event["type"] == "attack"
    assert attack_event["attack_bonus"] == 5
    assert attack_event["d20"] == 18
    assert attack_event["attack_total"] == 23
    assert attack_event["hit"] is True
    assert attack_event["damage"] == [
        {"dice": "1d10", "amount": 7, "type": "Fire", "critical": False}
    ]
    assert damage_event["hp_after"] == 3

    character = await get_character_row(db_session, character_id)
    assert character.current_hp == character.max_hp

    state = await get_scene(db_session, campaign_id)
    assert state["combat"]["round"] == 2


async def test_short_rest_spends_hit_die(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    character_id, campaign_id = await setup_campaign(
        client, "shortrest@example.com"
    )
    character = await get_character_row(db_session, character_id)
    character.current_hp = 3
    await db_session.commit()

    roll_generator.die_sequence = [1]

    exchange = await send_turn(client, campaign_id, "Делаю короткий отдых.")
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    event = combat["events"][0]
    assert event["type"] == "short_rest"
    assert event["hp_before"] == 3
    assert event["hp_after"] == 5
    assert event["hit_dice_spent"] == 1
    assert event["hit_dice_remaining"] == 0

    character = await get_character_row(db_session, character_id)
    assert character.current_hp == 5
    assert character.data["hit_dice"]["remaining"] == 0


async def test_long_rest_restores_everything(
    client: AsyncClient,
    db_session,
) -> None:
    character_id, campaign_id = await setup_campaign(
        client, "longrest@example.com"
    )
    character = await get_character_row(db_session, character_id)
    character.current_hp = 2
    character.temp_hp = 5
    character.data = {
        **character.data,
        "hit_dice": {**character.data["hit_dice"], "remaining": 0},
    }
    await db_session.commit()

    exchange = await send_turn(client, campaign_id, "Устраиваем долгий отдых.")
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    event = combat["events"][0]
    assert event["type"] == "long_rest"
    assert event["hp_before"] == 2
    assert event["hp_after"] == character.max_hp
    assert event["temp_hp_removed"] == 5
    assert event["hit_dice_restored"] == 1

    character = await get_character_row(db_session, character_id)
    assert character.current_hp == character.max_hp
    assert character.temp_hp == 0
    assert character.data["hit_dice"]["remaining"] == 1
    assert character.data["hit_dice"]["total"] == 1


async def test_death_save_nat20_regains_one_hp(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    character_id, campaign_id = await setup_campaign(
        client, "deathsave@example.com"
    )
    character = await get_character_row(db_session, character_id)
    character.current_hp = 0
    await db_session.commit()

    roll_generator.d20_sequence = [20]

    exchange = await send_turn(
        client, campaign_id, "Делаю спасбросок от смерти."
    )
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    assert "round" not in combat
    event = combat["events"][0]
    assert event["type"] == "death_save"
    assert event["d20"] == 20
    assert event["outcome"] == "critical_success"
    assert event["hp_regained"] == 1

    character = await get_character_row(db_session, character_id)
    assert character.current_hp == 1
    assert character.data["death_saves"]["successes"] == 0


async def test_monster_crit_kills_character_and_ends_combat(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(
        client, "critdeath@example.com"
    )
    await add_sheet_attack(
        client,
        character_id,
        name="Кинжал",
        attack_bonus=5,
        damage="1d4+3 Piercing",
    )
    roll_generator.d20_sequence = [14, 16, 20]
    roll_generator.die_sequence = [6, 6]

    exchange = await send_turn(
        client, campaign_id, "Я атакую гоблина кинжалом."
    )
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    assert combat["round"] == 1
    assert combat["combat_over"] is True
    monster_attack, damage_one, failure_event = combat["events"]
    assert monster_attack["critical"] is True
    assert monster_attack["damage"] == [
        {"dice": "1d6+2", "amount": 14, "type": "Slashing", "critical": True},
    ]
    assert damage_one["hp_before"] == 7
    assert damage_one["hp_after"] == 0
    assert failure_event["type"] == "death_save_failure"
    assert failure_event["failures_added"] == 0
    assert failure_event["dead"] is True
    assert failure_event["source"] == "Гоблин (Scimitar): массивный урон"

    character = await get_character_row(db_session, character_id)
    assert character.current_hp == 0
    assert character.data["death_saves"]["dead"] is True
    state = await get_scene(db_session, campaign_id)
    assert state["creatures"] == {}
    assert state["combat"] is None

    message = await last_user_message(db_session, campaign_id)
    assert message.message_metadata["combat_deferred_reason"] == (
        "персонаж погиб до своего хода, действие пропущено"
    )


async def test_rest_blocked_in_active_combat(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(
        client, "restcombat@example.com"
    )
    await add_sheet_attack(
        client,
        character_id,
        name="Кинжал",
        attack_bonus=5,
        damage="1d4+3 Piercing",
    )
    roll_generator.d20_sequence = [14, 16, 12, 18]
    roll_generator.die_sequence = [1, 1, 3]
    await send_turn(client, campaign_id, "Я атакую гоблина кинжалом.")

    calls = roll_generator.calls
    scene_before = await get_scene(db_session, campaign_id)
    exchange = await send_turn(client, campaign_id, "Делаю короткий отдых.")
    assert exchange["user_message"]["combat"] is None
    assert roll_generator.calls == calls
    assert await get_scene(db_session, campaign_id) == scene_before

    message = await last_user_message(db_session, campaign_id)
    assert message.message_metadata["combat_deferred_reason"] == (
        "нельзя отдыхать в активном бою"
    )


async def test_monster_condition_on_hit_written(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(
        client, "wolfcond@example.com"
    )
    await add_sheet_attack(
        client,
        character_id,
        name="Кинжал",
        attack_bonus=5,
        damage="1d4+3 Piercing",
    )
    await send_turn(client, campaign_id, "Я осматриваюсь.")
    scene = await get_scene(db_session, campaign_id)
    scene["creatures"] = {
        "c-1": {
            **_scene_creature("c-1", "Giant Centipede", "Волк"),
            "hp": 11,
            "max_hp": 11,
        }
    }
    await set_scene(db_session, campaign_id, scene)
    roll_generator.d20_sequence = [14, 18, 15, 20]
    roll_generator.die_sequence = [1, 4, 1]

    exchange = await send_turn(client, campaign_id, "Я атакую волка кинжалом.")
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    monster_attack, _damage_event, condition_event, attack, wolf_damage = (
        combat["events"]
    )
    assert monster_attack["attacker"] == "Волк"
    assert monster_attack["action"] == "Bite"
    assert monster_attack["hit"] is True
    assert condition_event["type"] == "condition"
    assert condition_event["target"] == "Ariel"
    assert condition_event["condition"] == "Poisoned"
    assert condition_event["source"] == "Волк (Bite)"
    assert attack["critical"] is True
    assert attack["damage"] == [
        {"dice": "1d4+3", "amount": 8, "type": "Piercing", "critical": True}
    ]
    assert wolf_damage["hp_after"] == 3

    condition_rows = list(
        await db_session.scalars(
            select(CharacterCondition).where(
                CharacterCondition.character_id == UUID(str(character_id))
            )
        )
    )
    assert [(row.condition_key, row.source) for row in condition_rows] == [
        ("Poisoned", "Волк (Bite)")
    ]
    assert condition_rows[0].applied_sequence == 4

    character = await get_character_row(db_session, character_id)
    assert character.current_hp == 4
    state = await get_scene(db_session, campaign_id)
    assert state["combat"]["round"] == 2


async def test_monster_damage_breaks_concentration(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(
        client, "concent@example.com"
    )
    await add_sheet_attack(
        client,
        character_id,
        name="Кинжал",
        attack_bonus=5,
        damage="1d4+3 Piercing",
    )
    character = await get_character_row(db_session, character_id)
    character.data = {
        **character.data,
        "concentration": {
            "catalog_item_id": "00000000-0000-0000-0000-000000000000",
            "name": "Hold Person",
        },
    }
    await db_session.commit()

    roll_generator.d20_sequence = [14, 16, 10, 5, 18]
    roll_generator.die_sequence = [1, 3]

    exchange = await send_turn(
        client, campaign_id, "Я атакую гоблина кинжалом."
    )
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    event_types = [event["type"] for event in combat["events"]]
    assert "concentration_save" in event_types
    assert "concentration_break" in event_types
    save_event = combat["events"][2]
    assert save_event["type"] == "concentration_save"
    assert save_event["ability"] == "constitution"
    assert save_event["d20"] == 5
    assert save_event["modifier"] == 1
    assert save_event["total"] == 6
    assert save_event["dc"] == 10
    assert save_event["success"] is False
    break_event = combat["events"][3]
    assert break_event["type"] == "concentration_break"
    assert break_event["spell"] == "Hold Person"

    character = await get_character_row(db_session, character_id)
    assert character.data["concentration"] is None
    assert character.current_hp == 4


async def test_replay_reuses_combat_without_reroll(
    client: AsyncClient,
    db_session,
    fake_chat,
    roll_generator: FixedRollGenerator,
) -> None:
    from app.services.llm import ProviderUnavailableError

    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(client, "replay@example.com")
    await add_sheet_attack(
        client,
        character_id,
        name="Кинжал",
        attack_bonus=5,
        damage="1d4+3 Piercing",
    )
    roll_generator.d20_sequence = [14, 16, 12, 18]
    roll_generator.die_sequence = [1, 3]

    fake_chat.fail_next = ProviderUnavailableError("провайдер недоступен")
    response = await client.post(
        f"/api/v1/campaigns/{campaign_id}/messages",
        json={
            "content": "Я атакую гоблина кинжалом.",
            "client_message_id": "replay-1",
        },
    )
    assert response.status_code == 503
    calls_after_first = roll_generator.calls
    assert calls_after_first > 0
    scene_before = await get_scene(db_session, campaign_id)
    condition_rows_before = len(
        list(
            await db_session.scalars(
                select(CharacterCondition).where(
                    CharacterCondition.character_id == UUID(str(character_id))
                )
            )
        )
    )

    exchange = await send_turn(
        client,
        campaign_id,
        "Я атакую гоблина кинжалом.",
        client_message_id="replay-1",
    )
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    player_attack = combat["events"][2]
    assert player_attack["type"] == "attack"
    assert player_attack["d20"] == 18
    assert roll_generator.calls == calls_after_first
    assert await get_scene(db_session, campaign_id) == scene_before
    condition_rows_after = len(
        list(
            await db_session.scalars(
                select(CharacterCondition).where(
                    CharacterCondition.character_id == UUID(str(character_id))
                )
            )
        )
    )
    assert condition_rows_after == condition_rows_before


def test_cast_heal_resets_death_saves_above_zero() -> None:
    from app.services.combat import _execute_cast_heal

    character = SimpleNamespace(
        name="Ariel",
        current_hp=0,
        max_hp=7,
        temp_hp=0,
        data={
            "death_saves": {
                "successes": 1,
                "failures": 2,
                "stable": False,
                "dead": False,
            }
        },
    )
    events: list[Any] = []
    generator = FixedRollGenerator(die_sequence=[4, 4])
    _execute_cast_heal(
        character,
        catalog_name="Healing Word",
        spell_mod=3,
        generator=generator,
        healing_structured=None,
        slot_level=None,
        events=events,
    )
    assert character.current_hp == 7
    assert character.data["death_saves"] == {
        "successes": 0,
        "failures": 0,
        "stable": False,
        "dead": False,
    }
    assert events[0].type == "heal"
    assert events[0].hp_after == 7


def test_guard_allows_numbers_from_events() -> None:
    combat = {
        "version": 1,
        "kind": "combat",
        "round": 2,
        "initiative": [],
        "events": [
            {
                "type": "attack",
                "attacker": "Ariel",
                "target": "Goblin",
                "attack_bonus": 5,
                "d20": 16,
                "dice": [16],
                "mode": "normal",
                "target_ac": 15,
                "hit": True,
                "critical": False,
                "attack_total": 21,
                "damage": [
                    {"dice": "1d4+3", "amount": 6, "type": "Piercing", "critical": False}
                ],
            },
            {
                "type": "damage",
                "target": "Goblin",
                "hp_before": 10,
                "hp_after": 4,
                "temp_hp_before": 0,
                "temp_hp_after": 0,
                "amount": 6,
                "damage_type": "Piercing",
                "knocked_out": False,
                "dead": False,
            },
        ],
    }
    assert not _has_fabricated_mechanics(
        "Кинжал находит цель: итог атаки 21 против AC 15, урон 6, раунд 2.",
        None,
        combat,
    )
    assert _has_fabricated_mechanics(
        "Урон составил 99, итог атаки 30.",
        None,
        combat,
    )
    assert _has_fabricated_mechanics(
        "Урон составил 6.",
        None,
        None,
    )


async def test_cast_save_success_halves_damage(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(
        client, "bh-half@example.com"
    )
    items = await load_catalog_rows(db_session, [burning_hands_row()])
    await add_sheet_spell(
        client,
        character_id,
        name="Burning Hands",
        level=1,
        catalog_item_id=str(items["Burning Hands"].id),
    )

    roll_generator.d20_sequence = [14, 16, 2, 15]
    roll_generator.die_sequence = [2, 2, 2]

    exchange = await send_turn(
        client, campaign_id, "Накладываю горящие руки на гоблина."
    )
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    monster_attack, damage_event, save_event = combat["events"]
    assert monster_attack["type"] == "monster_attack"
    assert monster_attack["hit"] is False
    assert damage_event["type"] == "damage"
    assert damage_event["target"] == "Гоблин"
    assert damage_event["hp_before"] == 10
    assert damage_event["hp_after"] == 7
    assert save_event["type"] == "save"
    assert save_event["actor"] == "Гоблин"
    assert save_event["ability"] == "dexterity"
    assert save_event["dc"] == 13
    assert save_event["d20"] == 15
    assert save_event["modifier"] == 2
    assert save_event["total"] == 17
    assert save_event["success"] is True
    assert save_event["save_effect"] == "half"
    assert save_event["slot_level"] == 1
    assert save_event["damage"] == [
        {"dice": "3d6", "amount": 3, "type": "Fire", "critical": False}
    ]

    character = await get_character_row(db_session, character_id)
    assert character.data["spell_slots"]["slots"]["1"]["remaining"] == 1
    state = await get_scene(db_session, campaign_id)
    assert state["combat"]["round"] == 2


async def test_upcast_heal_uses_declared_slot_and_catalog_dice(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    character_id, campaign_id = await setup_campaign(
        client, "upcast-heal@example.com", level=5
    )
    items = await load_catalog_rows(db_session, [cure_wounds_row()])
    await add_sheet_spell(
        client,
        character_id,
        name="Cure Wounds",
        level=1,
        catalog_item_id=str(items["Cure Wounds"].id),
    )
    character = await get_character_row(db_session, character_id)
    character.current_hp = 3
    await db_session.commit()

    roll_generator.die_sequence = [4, 4, 4, 4, 4, 4]

    exchange = await send_turn(
        client, campaign_id, "Кастую исцеление ран ячейкой 3 уровня."
    )
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    heal_event = combat["events"][0]
    assert heal_event["type"] == "heal"
    assert heal_event["target"] == "Ariel"
    assert heal_event["hp_before"] == 3
    assert heal_event["hp_after"] == 27
    assert heal_event["amount"] == 24

    character = await get_character_row(db_session, character_id)
    assert character.current_hp == 27
    slots = character.data["spell_slots"]["slots"]
    assert slots["1"]["remaining"] == 4
    assert slots["2"]["remaining"] == 3
    assert slots["3"]["remaining"] == 1

    message = await last_user_message(db_session, campaign_id)
    assert message.message_metadata["intent"]["slot_level"] == 3


async def test_warlock_casts_at_pact_slot_level(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    character_id, campaign_id = await setup_warlock_campaign(
        client, "warlock-upcast@example.com", level=5
    )
    items = await load_catalog_rows(db_session, [cure_wounds_row()])
    await add_sheet_spell(
        client,
        character_id,
        name="Cure Wounds",
        level=1,
        catalog_item_id=str(items["Cure Wounds"].id),
    )
    character = await get_character_row(db_session, character_id)
    assert character.data["spell_slots"] == {
        "progression": "warlock",
        "total": 2,
        "remaining": 2,
        "slot_level": 3,
    }
    character.current_hp = 3
    await db_session.commit()

    roll_generator.die_sequence = [4, 4, 4, 4, 4, 4]

    exchange = await send_turn(client, campaign_id, "Кастую исцеление ран.")
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    heal_event = combat["events"][0]
    assert heal_event["hp_before"] == 3
    assert heal_event["hp_after"] == 30
    assert heal_event["amount"] == 27

    character = await get_character_row(db_session, character_id)
    assert character.current_hp == 30
    assert character.data["spell_slots"]["remaining"] == 1
    assert character.data["spell_slots"]["slot_level"] == 3


async def test_short_rest_spends_declared_hit_dice(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    character_id, campaign_id = await setup_campaign(
        client, "shortrest-two@example.com", level=3
    )
    character = await get_character_row(db_session, character_id)
    character.current_hp = 3
    await db_session.commit()

    roll_generator.die_sequence = [3, 2]

    exchange = await send_turn(
        client, campaign_id, "Короткий отдых, трачу 2 кости хитов."
    )
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    event = combat["events"][0]
    assert event["type"] == "short_rest"
    assert event["hp_before"] == 3
    assert event["hp_after"] == 10
    assert event["hit_dice_spent"] == 2
    assert event["hit_dice_remaining"] == 1
    assert "slots_restored" not in event

    character = await get_character_row(db_session, character_id)
    assert character.current_hp == 10
    assert character.data["hit_dice"]["remaining"] == 1

    message = await last_user_message(db_session, campaign_id)
    assert message.message_metadata["intent"]["hit_dice_count"] == 2


async def test_long_rest_full_canon_package(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    character_id, campaign_id = await setup_campaign(
        client, "longfull@example.com"
    )
    character = await get_character_row(db_session, character_id)
    character.current_hp = 2
    character.temp_hp = 5
    character.data = {
        **character.data,
        "hit_dice": {**character.data["hit_dice"], "remaining": 0},
        "spell_slots": {
            **character.data["spell_slots"],
            "slots": {"1": {"total": 2, "remaining": 0}},
        },
        "death_saves": {
            "successes": 0,
            "failures": 2,
            "stable": False,
            "dead": False,
        },
        "concentration": {
            "catalog_item_id": "00000000-0000-0000-0000-000000000000",
            "name": "Hold Person",
        },
    }
    db_session.add(
        CharacterCondition(
            character_id=UUID(str(character_id)),
            condition_key="Exhaustion",
            source="Голод",
            level=2,
            duration=None,
            applied_sequence=1,
        )
    )
    await db_session.commit()

    calls = roll_generator.calls
    exchange = await send_turn(client, campaign_id, "Устраиваем долгий отдых.")
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    rest_event, break_event, condition_event = combat["events"]
    assert rest_event["type"] == "long_rest"
    assert rest_event["hp_before"] == 2
    assert rest_event["hp_after"] == 7
    assert rest_event["temp_hp_removed"] == 5
    assert rest_event["hit_dice_restored"] == 1
    assert rest_event["slots_restored"] == {"1": 2}
    assert rest_event["death_saves_reset"] is True
    assert break_event["type"] == "concentration_break"
    assert break_event["actor"] == "Ariel"
    assert break_event["spell"] == "Hold Person"
    assert condition_event["type"] == "condition"
    assert condition_event["condition"] == "Exhaustion"
    assert condition_event["target"] == "Ariel"
    assert condition_event["source"] == "долгий отдых"
    assert condition_event["reason"] == "reduced"
    assert condition_event["level"] == 1
    assert roll_generator.calls == calls

    character = await get_character_row(db_session, character_id)
    assert character.current_hp == 7
    assert character.temp_hp == 0
    assert character.data["hit_dice"]["remaining"] == 1
    assert character.data["spell_slots"]["slots"]["1"]["remaining"] == 2
    assert character.data["death_saves"] == {
        "successes": 0,
        "failures": 0,
        "stable": False,
        "dead": False,
    }
    assert character.data["concentration"] is None
    condition_rows = list(
        await db_session.scalars(
            select(CharacterCondition).where(
                CharacterCondition.character_id == UUID(str(character_id))
            )
        )
    )
    assert [(row.condition_key, row.level) for row in condition_rows] == [
        ("Exhaustion", 1)
    ]

    exchange = await send_turn(client, campaign_id, "Снова долгий отдых.")
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    second_rest, removed_event = combat["events"]
    assert second_rest["type"] == "long_rest"
    assert "hit_dice_restored" not in second_rest
    assert "slots_restored" not in second_rest
    assert "death_saves_reset" not in second_rest
    assert removed_event["reason"] == "removed"
    assert "level" not in removed_event

    condition_rows = list(
        await db_session.scalars(
            select(CharacterCondition).where(
                CharacterCondition.character_id == UUID(str(character_id))
            )
        )
    )
    assert condition_rows == []


async def add_character_condition(
    db_session,
    character_id: str,
    *,
    condition_key: str,
    level: int | None = None,
    duration: dict | None = None,
) -> None:
    db_session.add(
        CharacterCondition(
            character_id=UUID(str(character_id)),
            condition_key=condition_key,
            source="тестовое состояние",
            level=level,
            duration=duration,
            applied_sequence=1,
        )
    )
    await db_session.commit()


async def test_round_tick_expires_character_condition(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(
        client, "tickrounds@example.com"
    )
    await add_sheet_attack(
        client,
        character_id,
        name="Кинжал",
        attack_bonus=5,
        damage="1d4+3 Piercing",
    )
    await add_character_condition(
        db_session,
        character_id,
        condition_key="Charmed",
        duration={"kind": "rounds", "rounds": 1},
    )
    roll_generator.d20_sequence = [10, 14, 12, 18]
    roll_generator.die_sequence = [1, 1, 3]

    exchange = await send_turn(client, campaign_id, "Я атакую гоблина кинжалом.")

    combat = exchange["user_message"]["combat"]
    assert combat is not None
    removal = combat["events"][-1]
    assert removal["type"] == "condition"
    assert removal["condition"] == "Charmed"
    assert removal["reason"] == "removed"
    assert removal["target"] == "Ariel"

    rows = list(
        await db_session.scalars(
            select(CharacterCondition).where(
                CharacterCondition.character_id == UUID(str(character_id))
            )
        )
    )
    assert rows == []


def _goblin_creature(creature_id: str) -> dict:
    return {
        "id": creature_id,
        "key": "Goblin Warrior",
        "name": "Гоблин",
        "is_monster": True,
        "ac": 15,
        "hp": 10,
        "max_hp": 10,
        "temp_hp": 0,
        "initiative_bonus": 2,
        "conditions": {},
        "uses_left": {},
        "dead": False,
    }


async def test_same_name_creatures_require_disambiguation(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(
        client, "twogoblins@example.com"
    )
    await add_sheet_attack(
        client,
        character_id,
        name="Кинжал",
        attack_bonus=5,
        damage="1d4+3 Piercing",
    )
    await send_turn(client, campaign_id, "Я осматриваюсь.")  # создаёт сцену
    scene = await get_scene(db_session, campaign_id)
    scene["creatures"] = {
        "c-1": _goblin_creature("c-1"),
        "c-2": _goblin_creature("c-2"),
    }
    await set_scene(db_session, campaign_id, scene)

    exchange = await send_turn(client, campaign_id, "Я атакую гоблина кинжалом.")

    assert exchange["user_message"]["combat"] is None
    assert roll_generator.calls == 0
    message = await last_user_message(db_session, campaign_id)
    assert message.message_metadata["combat_deferred_reason"] == (
        "уточни цель: несколько существ «Гоблин» — 1-й, 2-й"
    )
    assert (await get_scene(db_session, campaign_id))["creatures"] == {
        "c-1": _goblin_creature("c-1"),
        "c-2": _goblin_creature("c-2"),
    }


async def test_monster_save_action_rolls_character_save(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(
        client, "ankhegsave@example.com"
    )
    await add_sheet_attack(
        client,
        character_id,
        name="Кинжал",
        attack_bonus=5,
        damage="1d4+3 Piercing",
    )
    roll_generator.d6 = 6
    roll_generator.d20_sequence = [10, 2, 18, 5]
    roll_generator.die_sequence = [3, 1, 1, 1, 1]

    exchange = await send_turn(client, campaign_id, "Я атакую анкега кинжалом.")

    combat = exchange["user_message"]["combat"]
    assert combat is not None
    assert "note" not in combat
    attack, ankheg_damage, save_event, character_damage = combat["events"]
    assert attack["type"] == "attack"
    assert ankheg_damage["hp_after"] == 39
    assert save_event["type"] == "save"
    assert save_event["actor"] == "Ariel"
    assert save_event["action"] == "Acid Spray"
    assert save_event["ability"] == "dexterity"
    assert save_event["dc"] == 12
    assert save_event["d20"] == 5
    assert save_event["modifier"] == 2
    assert save_event["total"] == 7
    assert save_event["success"] is False
    assert save_event["save_effect"] == "half"
    assert save_event["damage"] == [
        {"dice": "4d6", "amount": 4, "type": "Acid", "critical": False}
    ]
    assert character_damage["type"] == "damage"
    assert character_damage["target"] == "Ariel"
    assert character_damage["hp_after"] == 3


async def _set_character_data(db_session, character_id: str, mutate) -> None:
    character = await db_session.get(Character, UUID(str(character_id)))
    assert character is not None
    data = dict(character.data or {})
    mutate(data)
    character.data = data
    await db_session.commit()


async def test_short_rest_restores_class_resources(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    character_id, campaign_id = await setup_campaign(
        client,
        "restresources@example.com",
        character_class="Fighter",
        constitution=14,
    )

    def spend(data: dict) -> None:
        resources = data.get("class_resources") or {}
        entry = resources.get("second_wind")
        if isinstance(entry, dict):
            data["class_resources"] = {
                **resources,
                "second_wind": {**entry, "remaining": 1},
            }
        data["rage"] = {"rounds_left": 3, "damage_bonus": 2}
        data["dodge"] = {"until": "start_of_next_turn", "round": 1}

    await _set_character_data(db_session, character_id, spend)
    roll_generator.die_sequence = [6]

    exchange = await send_turn(client, campaign_id, "Делаю короткий отдых.")

    combat = exchange["user_message"]["combat"]
    assert combat is not None
    event = combat["events"][0]
    assert event["type"] == "short_rest"
    assert event["resources_restored"] == {"second_wind": 1}

    character = await db_session.get(Character, UUID(str(character_id)))
    assert character is not None
    resources = character.data["class_resources"]
    assert resources["second_wind"] == {"total": 2, "remaining": 2}
    assert character.data["rage"] is None
    assert character.data["dodge"] is None


async def test_rage_activation_spends_resource_and_boosts_damage(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    battleaxe = CatalogRow(
        category="weapon",
        name="Battleaxe",
        level=None,
        school=None,
        properties={
            "damage": "1d8 Slashing",
            "ranged": False,
            "finesse": False,
        },
    )
    await load_catalog(db_session, [battleaxe])
    axe_item = await db_session.scalar(
        select(CatalogItem).where(CatalogItem.name == "Battleaxe")
    )
    assert axe_item is not None
    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(
        client,
        "ragebarb@example.com",
        character_class="Barbarian",
        strength=16,
        max_hp=12,
        armor_class=14,
    )
    response = await client.patch(
        f"/api/v1/characters/{character_id}/sheet",
        json={
            "inventory": [
                {
                    "name": "Battleaxe",
                    "quantity": 1,
                    "catalog_item_id": str(axe_item.id),
                }
            ]
        },
    )
    assert response.status_code == 200, response.text

    exchange = await send_turn(client, campaign_id, "Впадаю в ярость!")

    combat = exchange["user_message"]["combat"]
    assert combat is not None
    rage_event, resource_event, ability_event = combat["events"]
    assert rage_event["type"] == "rage"
    assert rage_event["state"] == "start"
    assert rage_event["damage_bonus"] == 2
    assert resource_event["type"] == "resource"
    assert resource_event["resource"] == "rages"
    assert resource_event["spent"] == 1
    assert resource_event["remaining"] == 1
    assert resource_event["total"] == 2
    assert ability_event["type"] == "ability"
    assert ability_event["ability"] == "rage"

    roll_generator.d20_sequence = [14, 16, 12, 18]
    roll_generator.die_sequence = [1, 4]

    exchange = await send_turn(
        client, campaign_id, "Атакую гоблина боевым топором."
    )

    combat = exchange["user_message"]["combat"]
    assert combat is not None
    events = combat["events"]
    attack = next(
        event for event in events if event["type"] == "attack"
    )
    assert attack["hit"] is True
    assert len(attack["damage"]) == 2
    assert attack["damage"][0]["dice"] == "1d8"
    assert attack["damage"][0]["amount"] == 4
    assert attack["damage"][1] == {
        "dice": "+2",
        "amount": 2,
        "type": None,
        "critical": False,
    }
    goblin_damage = next(
        event
        for event in events
        if event.get("type") == "damage" and event["target"] == "Гоблин"
    )
    assert goblin_damage["hp_after"] == 4

    roll_generator.d20_sequence = [2]
    exchange = await send_turn(client, campaign_id, "Завершаю ярость.")

    combat = exchange["user_message"]["combat"]
    assert combat is not None
    end_event = next(
        event for event in combat["events"] if event["type"] == "rage"
    )
    assert end_event["state"] == "end"
    assert end_event["reason"] == "завершена игроком"
    character = await db_session.get(Character, UUID(str(character_id)))
    assert character is not None
    assert character.data["rage"] is None


async def test_second_wind_heals_and_spends(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    character_id, campaign_id = await setup_campaign(
        client,
        "secondwind@example.com",
        character_class="Fighter",
        constitution=14,
        max_hp=10,
    )

    def damage(data: dict) -> None:
        del data

    await _set_character_data(db_session, character_id, damage)
    character = await db_session.get(Character, UUID(str(character_id)))
    assert character is not None
    character.current_hp = 4
    await db_session.commit()
    roll_generator.die_sequence = [6]

    exchange = await send_turn(
        client, campaign_id, "Использую второе дыхание."
    )

    combat = exchange["user_message"]["combat"]
    assert combat is not None
    heal_event, resource_event, ability_event = combat["events"]
    assert heal_event["type"] == "heal"
    assert heal_event["hp_before"] == 4
    assert heal_event["amount"] == 7
    assert heal_event["hp_after"] == 11
    assert resource_event["resource"] == "second_wind"
    assert resource_event["remaining"] == 1
    assert ability_event["ability"] == "second_wind"


def _scene_creature(creature_id: str, key: str, name: str) -> dict:
    return {
        "id": creature_id,
        "key": key,
        "name": name,
        "is_monster": True,
        "ac": 15,
        "hp": 10,
        "max_hp": 10,
        "temp_hp": 0,
        "initiative_bonus": 2,
        "conditions": {},
        "uses_left": {},
        "dead": False,
    }


async def test_turn_undead_saves_against_scene_undead(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    _character_id, campaign_id = await setup_campaign(
        client,
        "turnundead@example.com",
        character_class="Cleric",
        level=2,
        wisdom=16,
    )
    await send_turn(client, campaign_id, "Я осматриваюсь.")
    scene = await get_scene(db_session, campaign_id)
    scene["creatures"] = {
        "c-1": _scene_creature("c-1", "Skeleton", "Скелет"),
        "c-2": _scene_creature("c-2", "Goblin Warrior", "Гоблин"),
    }
    await set_scene(db_session, campaign_id, scene)
    roll_generator.d20_sequence = [2]

    exchange = await send_turn(client, campaign_id, "Использую изгнание нежити.")

    combat = exchange["user_message"]["combat"]
    assert combat is not None
    resource_event, ability_event, save_event = combat["events"][:3]
    assert resource_event["resource"] == "channel_divinity"
    assert resource_event["remaining"] == 1
    assert ability_event["ability"] == "turn_undead"
    assert save_event["actor"] == "Скелет"
    assert save_event["ability"] == "wisdom"
    assert save_event["dc"] == 13
    assert save_event["action"] == "Turn Undead"
    assert save_event["modifier"] == -1
    assert save_event["total"] == 1
    assert save_event["success"] is False
    condition_events = [
        event for event in combat["events"] if event.get("type") == "condition"
    ]
    assert [event["condition"] for event in condition_events] == [
        "Frightened",
        "Incapacitated",
    ]
    state = await get_scene(db_session, campaign_id)
    skeleton_conditions = state["creatures"]["c-1"]["conditions"]
    assert set(skeleton_conditions) == {"Frightened", "Incapacitated"}
    assert skeleton_conditions["Frightened"]["duration"] == {
        "kind": "until_damage",
        "rounds": 10,
    }
    assert state["creatures"]["c-2"]["conditions"] == {}


async def test_dodge_costs_focus_and_penalizes_monster_attacks(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(
        client,
        "dodgemonk@example.com",
        character_class="Monk",
        level=2,
        dexterity=16,
        wisdom=14,
    )
    await add_sheet_attack(
        client,
        character_id,
        name="Кинжал",
        attack_bonus=5,
        damage="1d4+3 Piercing",
    )
    roll_generator.d20_sequence = [10, 5, 18]
    roll_generator.die_sequence = [3]
    exchange = await send_turn(client, campaign_id, "Я атакую гоблина кинжалом.")
    assert exchange["user_message"]["combat"] is not None

    roll_generator.d20_sequence = [11, 3]
    roll_generator.die_sequence = []
    exchange = await send_turn(client, campaign_id, "Уклоняюсь.")

    combat = exchange["user_message"]["combat"]
    assert combat is not None
    resource_event, ability_event, monster_attack = combat["events"]
    assert resource_event["type"] == "resource"
    assert resource_event["resource"] == "focus_points"
    assert resource_event["remaining"] == 1
    assert ability_event["ability"] == "dodge"
    assert monster_attack["type"] == "monster_attack"
    assert monster_attack["mode"] == "disadvantage"
    assert monster_attack["dice"] == [11, 3]
    assert monster_attack["d20"] == 3
    assert monster_attack["hit"] is False


async def _set_hp(
    db_session,
    character_id: str,
    current_hp: int,
    max_hp: int,
) -> None:
    character = await db_session.get(Character, UUID(str(character_id)))
    assert character is not None
    character.current_hp = current_hp
    character.max_hp = max_hp
    await db_session.commit()


def _dragon_creature() -> dict:
    return {
        "id": "c-1",
        "key": "Adult Black Dragon",
        "name": "Дракон",
        "is_monster": True,
        "ac": 19,
        "hp": 195,
        "max_hp": 195,
        "temp_hp": 0,
        "initiative_bonus": 12,
        "conditions": {},
        "uses_left": {},
        "dead": False,
    }


async def test_dragon_uses_recharge_breath_before_multiattack(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(
        client, "dragonbreath@example.com"
    )
    await add_sheet_attack(
        client,
        character_id,
        name="Кинжал",
        attack_bonus=5,
        damage="1d4+3 Piercing",
    )
    await send_turn(client, campaign_id, "Я осматриваюсь.")
    scene = await get_scene(db_session, campaign_id)
    scene["creatures"] = {"c-1": _dragon_creature()}
    await set_scene(db_session, campaign_id, scene)
    roll_generator.d6 = 6
    roll_generator.d20_sequence = [5, 2, 2]

    exchange = await send_turn(client, campaign_id, "Я атакую дракона кинжалом.")

    combat = exchange["user_message"]["combat"]
    assert combat is not None
    save_event, damage_event = combat["events"]
    assert save_event["type"] == "save"
    assert save_event["actor"] == "Ariel"
    assert save_event["action"] == "Acid Breath"
    assert save_event["ability"] == "dexterity"
    assert save_event["dc"] == 18
    assert save_event["total"] == 4
    assert save_event["success"] is False
    assert save_event["save_effect"] == "half"
    assert damage_event["type"] == "damage"
    assert damage_event["amount"] == 12
    assert damage_event["damage_type"] == "Acid"
    assert not any(
        event["type"] == "monster_attack" for event in combat["events"]
    )
    message = await last_user_message(db_session, campaign_id)
    assert message.message_metadata["combat_deferred_reason"] == (
        "персонаж без сознания, действие пропущено"
    )


async def test_stunning_strike_applies_stunned_on_failed_save(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(
        client,
        "stun@example.com",
        character_class="Monk",
        level=5,
        dexterity=16,
        wisdom=14,
        constitution=14,
    )
    await add_sheet_attack(
        client,
        character_id,
        name="Кинжал",
        attack_bonus=5,
        damage="1d4+3 Piercing",
    )
    roll_generator.d20_sequence = [10, 5, 18, 2]
    roll_generator.die_sequence = [3]

    exchange = await send_turn(
        client,
        campaign_id,
        "Бью гоблина кинжалом с оглушающим ударом.",
    )

    combat = exchange["user_message"]["combat"]
    assert combat is not None
    (
        attack,
        damage_event,
        resource_event,
        ability_event,
        save_event,
        condition_event,
    ) = combat["events"]
    assert attack["type"] == "attack"
    assert attack["hit"] is True
    assert damage_event["hp_after"] == 4
    assert resource_event["resource"] == "focus_points"
    assert resource_event["spent"] == 1
    assert resource_event["total"] == 5
    assert resource_event["remaining"] == 4
    assert ability_event["ability"] == "stunning_strike"
    assert ability_event["target"] == "Гоблин"
    assert save_event["type"] == "save"
    assert save_event["actor"] == "Гоблин"
    assert save_event["ability"] == "constitution"
    assert save_event["action"] == "Stunning Strike"
    assert save_event["dc"] == 13
    assert save_event["d20"] == 2
    assert save_event["modifier"] == 0
    assert save_event["success"] is False
    assert condition_event["type"] == "condition"
    assert condition_event["condition"] == "Stunned"
    assert condition_event["target"] == "Гоблин"
    assert combat["note"] == "Гоблин пропускает ход: бездействует"
    state = await get_scene(db_session, campaign_id)
    conditions = state["creatures"]["c-1"]["conditions"] if "c-1" in state[
        "creatures"
    ] else next(iter(state["creatures"].values()))["conditions"]
    assert conditions["Stunned"]["duration"] == {
        "kind": "end_of_next_turn",
        "applied_round": 1,
    }


def weapon_row(
    name: str,
    damage: str,
    *,
    ranged: bool = False,
    finesse: bool = False,
    traits: list[str] | None = None,
) -> CatalogRow:
    return CatalogRow(
        category="weapon",
        name=name,
        level=None,
        school=None,
        properties={
            "damage": damage,
            "ranged": ranged,
            "finesse": finesse,
            "traits": list(traits or []),
        },
    )


async def test_versatile_weapon_grip_changes_damage_die(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    items = await load_catalog_rows(
        db_session,
        [weapon_row("Longsword", "1d8 Slashing", traits=["Versatile (1d10)"])],
    )
    character_id, campaign_id = await setup_campaign(
        client,
        "versatile@example.com",
        character_class="Fighter",
        background="Criminal",
        background_ability_bonus={"dexterity": 2, "constitution": 1},
        strength=16,
        dexterity=14,
        constitution=14,
        intelligence=8,
        wisdom=10,
        charisma=8,
        max_hp=24,
        armor_class=16,
        data={"skill_proficiencies": ["Athletics", "Intimidation"]},
    )
    await add_sheet_inventory(
        client,
        character_id,
        name="Longsword",
        catalog_item_id=str(items["Longsword"].id),
    )
    roll_generator.d20_sequence = [15, 5, 10, 1]
    roll_generator.die_sequence = [2]

    exchange = await send_turn(
        client, campaign_id, "Атакую гоблина Longsword двумя руками."
    )
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    attack = next(
        event for event in combat["events"] if event["type"] == "attack"
    )
    assert attack["hit"] is True
    assert attack["damage"] == [
        {
            "dice": "1d10",
            "amount": 2,
            "type": "Slashing",
            "critical": False,
        }
    ]
    message = await last_user_message(db_session, campaign_id)
    assert message.message_metadata["intent"]["weapon_grip"] == "two_handed"

    roll_generator.d20_sequence = [10, 1]
    roll_generator.die_sequence = [3]
    exchange = await send_turn(
        client, campaign_id, "Атакую гоблина Longsword одной рукой."
    )
    combat = exchange["user_message"]["combat"]
    assert combat is not None
    attack = next(
        event for event in combat["events"] if event["type"] == "attack"
    )
    assert attack["damage"] == [
        {
            "dice": "1d8",
            "amount": 3,
            "type": "Slashing",
            "critical": False,
        }
    ]
    message = await last_user_message(db_session, campaign_id)
    assert message.message_metadata["intent"]["weapon_grip"] == "one_handed"


async def test_savage_attacker_rerolls_once_and_replays_without_rolling(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
    fake_chat,
) -> None:
    await seed_monsters(db_session)
    character_id, campaign_id = await setup_campaign(
        client,
        "savage@example.com",
        character_class="Fighter",
        background="Soldier",
        background_ability_bonus={"strength": 2, "dexterity": 1},
        strength=16,
        dexterity=14,
        constitution=14,
        intelligence=8,
        wisdom=10,
        charisma=8,
        max_hp=24,
        armor_class=16,
        data={"skill_proficiencies": ["Athletics", "Intimidation"]},
    )
    items = await load_catalog_rows(
        db_session,
        [weapon_row("Greatsword", "2d6 Slashing", traits=["Two-Handed"])],
    )
    await add_sheet_inventory(
        client,
        character_id,
        name="Greatsword",
        catalog_item_id=str(items["Greatsword"].id),
    )
    roll_generator.d20_sequence = [15, 5, 10, 1]
    roll_generator.die_sequence = [1, 1, 4, 4]

    first = await send_turn(
        client,
        campaign_id,
        "Атакую гоблина Greatsword.",
        client_message_id="savage-replay-1",
    )
    combat = first["user_message"]["combat"]
    assert combat is not None
    attack = next(
        event for event in combat["events"] if event["type"] == "attack"
    )
    assert attack["damage"] == [
        {
            "dice": "2d6",
            "amount": 8,
            "type": "Slashing",
            "critical": False,
            "applied_feats": ["Savage Attacker"],
            "alternate_amount": 2,
        }
    ]
    assert roll_generator.die_sequence == []
    prompt = fake_chat.answer_calls[-1][0].content
    assert "Беспощадный атакующий" in prompt
    assert "выбран 8, отброшен 2" in prompt
    calls_after_first = roll_generator.calls

    replay = await send_turn(
        client,
        campaign_id,
        "Атакую гоблина Greatsword.",
        client_message_id="savage-replay-1",
    )
    assert replay["user_message"]["combat"] == combat
    assert roll_generator.calls == calls_after_first
    assert roll_generator.die_sequence == []

    roll_generator.d20_sequence = [10, 1]
    roll_generator.die_sequence = [3, 3, 1, 1]
    second = await send_turn(
        client, campaign_id, "Атакую гоблина Greatsword."
    )
    second_combat = second["user_message"]["combat"]
    assert second_combat is not None
    second_attack = next(
        event
        for event in second_combat["events"]
        if event["type"] == "attack"
    )
    assert second_attack["damage"] == [
        {
            "dice": "2d6",
            "amount": 6,
            "type": "Slashing",
            "critical": False,
            "applied_feats": ["Savage Attacker"],
            "alternate_amount": 2,
        }
    ]


async def _rogue_setup(
    client: AsyncClient,
    db_session,
    email: str,
    *,
    level: int = 3,
    weapon: str = "Dagger",
    invisible: bool = True,
) -> tuple[str, str, dict[str, CatalogItem]]:
    await seed_monsters(db_session)
    items = await load_catalog_rows(
        db_session,
        [
            weapon_row(
                "Dagger",
                "1d4 Piercing",
                finesse=True,
                traits=["Finesse"],
            ),
            weapon_row(
                "Shortbow",
                "1d6 Piercing",
                ranged=True,
                traits=["Ammunition (Range 80/320; Arrow)", "Two-Handed"],
            ),
        ],
    )
    character_id, campaign_id = await setup_campaign(
        client,
        email,
        level=level,
        character_class="Rogue",
        background="Criminal",
        background_ability_bonus={"dexterity": 2, "constitution": 1},
        strength=8,
        dexterity=16,
        constitution=14,
        intelligence=12,
        wisdom=10,
        charisma=10,
        max_hp=24,
        armor_class=16,
        data={"skill_proficiencies": ["Deception", "Stealth"]},
    )
    if invisible:
        await add_character_condition(
            db_session, character_id, condition_key="Invisible"
        )
    return character_id, campaign_id, items


async def test_rogue_sneak_attack_with_advantage_and_replay(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
    fake_chat,
) -> None:
    _character_id, campaign_id, _items = await _rogue_setup(
        client, db_session, "sneak-adv@example.com"
    )
    roll_generator.d20_sequence = [18, 2, 15, 5, 1, 2]
    roll_generator.die_sequence = [2, 3, 4]

    first = await send_turn(
        client,
        campaign_id,
        "Атакую гоблина Dagger.",
        client_message_id="sneak-replay",
    )
    combat = first["user_message"]["combat"]
    assert combat is not None
    attack = next(
        event for event in combat["events"] if event["type"] == "attack"
    )
    assert attack["mode"] == "advantage"
    assert attack["hit"] is True
    assert attack["damage"] == [
        {
            "dice": "1d4",
            "amount": 2,
            "type": "Piercing",
            "critical": False,
        },
        {
            "dice": "2d6",
            "amount": 7,
            "type": "Piercing",
            "critical": False,
            "feature": "Sneak Attack",
        },
    ]
    damage = next(
        event for event in combat["events"] if event["type"] == "damage"
    )
    assert damage["hp_before"] == 10
    assert damage["hp_after"] == 1
    assert damage["dead"] is False
    prompt = fake_chat.answer_calls[-1][0].content
    assert "Скрытая атака" in prompt
    assert "2d6" in prompt
    assert roll_generator.die_sequence == []

    calls_after = roll_generator.calls
    replay = await send_turn(
        client,
        campaign_id,
        "Атакую гоблина Dagger.",
        client_message_id="sneak-replay",
    )
    assert replay["user_message"]["combat"] == combat
    assert roll_generator.calls == calls_after
    state = await get_scene(db_session, campaign_id)
    assert next(iter(state["creatures"].values()))["hp"] == 1

    roll_generator.d20_sequence = [12, 9]
    roll_generator.die_sequence = [1, 1, 2]
    second = await send_turn(
        client, campaign_id, "Атакую гоблина Dagger."
    )
    second_combat = second["user_message"]["combat"]
    assert second_combat is not None
    assert second_combat["combat_over"] is True
    second_attack = next(
        event
        for event in second_combat["events"]
        if event["type"] == "attack"
    )
    assert second_attack["damage"] == [
        {
            "dice": "1d4",
            "amount": 1,
            "type": "Piercing",
            "critical": False,
        },
        {
            "dice": "2d6",
            "amount": 3,
            "type": "Piercing",
            "critical": False,
            "feature": "Sneak Attack",
        },
    ]
    assert roll_generator.die_sequence == []


async def test_human_resourceful_grants_inspiration_on_long_rest(
    client: AsyncClient,
    db_session,
    fake_chat,
) -> None:
    character_id, campaign_id = await setup_campaign(
        client, "human-rest@example.com", species="Human"
    )
    first = await send_turn(
        client,
        campaign_id,
        "Устраиваем долгий отдых.",
        client_message_id="human-long-rest",
    )
    combat = first["user_message"]["combat"]
    assert combat is not None
    events = combat["events"]
    rest = events[0]
    assert rest["type"] == "long_rest"
    assert "resourceful" not in rest
    abilities = [
        event
        for event in events
        if event["type"] == "ability" and event["ability"] == "resourceful"
    ]
    assert len(abilities) == 1
    assert abilities[0]["actor"] == "Ariel"
    assert abilities[0]["detail"] == "героическое вдохновение получено"
    assert first["inspiration_awarded"] is False
    character = await get_character_row(db_session, character_id)
    assert character.inspiration is True
    prompt = fake_chat.answer_calls[-1][0].content
    assert "Сервер выдал персонажу вдохновение" in prompt
    assert "Сервер не выдавал вдохновение" not in prompt
    calls_after = len(fake_chat.answer_calls)

    replay = await send_turn(
        client,
        campaign_id,
        "Устраиваем долгий отдых.",
        client_message_id="human-long-rest",
    )
    assert replay["user_message"]["combat"] == combat
    assert len(fake_chat.answer_calls) == calls_after
    character = await get_character_row(db_session, character_id)
    assert character.inspiration is True

    second = await send_turn(
        client,
        campaign_id,
        "Ещё один долгий отдых.",
        client_message_id="human-long-rest-2",
    )
    second_combat = second["user_message"]["combat"]
    assert second_combat is not None
    second_abilities = [
        event
        for event in second_combat["events"]
        if event["type"] == "ability" and event["ability"] == "resourceful"
    ]
    assert len(second_abilities) == 1
    character = await get_character_row(db_session, character_id)
    assert character.inspiration is True


def _resistance_character(
    resistances: object = None,
    *,
    temp_hp: int = 0,
    rage: dict | None = None,
    concentration: dict | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        name="Ariel",
        current_hp=20,
        max_hp=20,
        temp_hp=temp_hp,
        data={
            "passive_effects": {"resistances": resistances},
            "rage": rage,
            "concentration": concentration,
            "ability_modifiers": {"constitution": 0},
            "death_saves": {
                "successes": 0,
                "failures": 0,
                "stable": False,
                "dead": False,
            },
        },
    )


async def test_passive_resistance_halves_character_damage(
    db_session,
) -> None:
    async def hit(
        damage_type: str,
        amount: int,
        *,
        resistances: object = None,
        temp_hp: int = 0,
        rage: dict | None = None,
    ) -> tuple[SimpleNamespace, list]:
        character = _resistance_character(
            resistances, temp_hp=temp_hp, rage=rage
        )
        events: list = []
        await _apply_character_damage(
            db_session,
            character,
            source="тест",
            damage_rolls=[DamageRoll("1d10", amount, damage_type)],
            events=events,
            generator=FixedRollGenerator(),
        )
        return character, events

    resisted, events = await hit("Poison", 9, resistances=["Poison"])
    assert resisted.current_hp == 16
    assert events[0].damage_amount == 4

    lower, _events = await hit("poison", 9, resistances=["Poison"])
    assert lower.current_hp == 16

    untyped, _events = await hit("Poison", 9, resistances=["Fire"])
    assert untyped.current_hp == 11

    invalid, _events = await hit("Poison", 9, resistances="Poison")
    assert invalid.current_hp == 11

    invalid_list, _events = await hit(
        "Poison", 9, resistances=[None, "", 5]
    )
    assert invalid_list.current_hp == 11

    zero, zero_events = await hit("Poison", 1, resistances=["Poison"])
    assert zero.current_hp == 20
    assert zero_events == []

    rounded, _events = await hit("Poison", 3, resistances=["Poison"])
    assert rounded.current_hp == 19

    absorbed, absorbed_events = await hit(
        "Poison", 9, resistances=["Poison"], temp_hp=5
    )
    assert absorbed.current_hp == 20
    assert absorbed.temp_hp == 1
    assert absorbed_events[0].temp_hp_before == 5
    assert absorbed_events[0].temp_hp_after == 1

    plain, _events = await hit("Slashing", 9, temp_hp=5)
    assert plain.current_hp == 16
    assert plain.temp_hp == 0

    once, _events = await hit(
        "Slashing",
        9,
        resistances=["Slashing"],
        rage={"rounds_left": 3, "damage_bonus": 2},
    )
    assert once.current_hp == 16


async def test_dwarven_resilience_advantage_against_poisoned_save_action(
    client: AsyncClient,
    db_session,
    roll_generator: FixedRollGenerator,
) -> None:
    await seed_monsters(db_session)
    dwarf_id, dwarf_campaign = await setup_campaign(
        client, "dwarf-save-action@example.com", species="Dwarf"
    )
    dwarf = await get_character_row(db_session, dwarf_id)
    poison_action = {
        "name": "Venom",
        "ability": "constitution",
        "dc": 10,
        "conditions_on_fail": ["Poisoned"],
    }

    async def run(
        action: dict,
        d20s: list[int],
        *,
        flags: dict | None = None,
    ) -> tuple[list, FixedRollGenerator]:
        events: list = []
        generator = FixedRollGenerator(d20_sequence=list(d20s))
        await _monster_save_action(
            db_session,
            dwarf,
            campaign_id=UUID(str(dwarf_campaign)),
            creature={"name": "Змея"},
            action=action,
            generator=generator,
            events=events,
            character_flags=flags or {},
            effects={},
        )
        return events, generator

    events, generator = await run(poison_action, [5, 17])
    assert events[0].d20 == 17
    assert generator.d20_sequence == []

    events, generator = await run(
        {**poison_action, "conditions_on_fail": ["poisoned"]}, [4, 16]
    )
    assert events[0].d20 == 16
    assert generator.d20_sequence == []

    events, generator = await run(
        poison_action,
        [8],
        flags={"disadvantage_on": ["saves_constitution"]},
    )
    assert events[0].d20 == 8
    assert generator.d20_sequence == []

    events, generator = await run(
        poison_action,
        [2, 15],
        flags={"advantage_on": ["saves_constitution"]},
    )
    assert events[0].d20 == 15
    assert generator.d20_sequence == []

    events, generator = await run(
        {**poison_action, "conditions_on_fail": ["Frightened"]}, [9]
    )
    assert events[0].d20 == 9
    assert generator.d20_sequence == []

    events, generator = await run(
        {
            "name": "Venom",
            "ability": "constitution",
            "dc": 10,
            "conditions_on_save": ["Poisoned"],
        },
        [9],
    )
    assert events[0].d20 == 9
    assert generator.d20_sequence == []

    events, generator = await run(
        {
            "name": "Venom",
            "ability": "constitution",
            "dc": 10,
            "damage": [{"dice": "1d6", "type": "Poison"}],
        },
        [9],
    )
    assert events[0].d20 == 9

    elf_id, elf_campaign = await setup_campaign(
        client, "elf-save-action@example.com", species="Elf"
    )
    elf = await get_character_row(db_session, elf_id)
    events = []
    generator = FixedRollGenerator(d20_sequence=[9])
    await _monster_save_action(
        db_session,
        elf,
        campaign_id=UUID(str(elf_campaign)),
        creature={"name": "Змея"},
        action={"name": "Venom", "ability": "constitution", "dc": 10},
        generator=generator,
        events=events,
        character_flags={},
        effects={},
    )
    assert events[0].d20 == 9


