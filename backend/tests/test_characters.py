from httpx import ASGITransport, AsyncClient

from app.main import app
from tests.fakes import FixedRollGenerator

PASSWORD = "correct horse battery staple"


def character_payload(name: str = "Ariel") -> dict:
    return {
        "name": name,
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
        "max_hp": 7,
        "armor_class": 12,
        "speed": 30,
        "notes": "Test character",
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


async def test_characters_require_authentication(client: AsyncClient) -> None:
    response = await client.get("/api/v1/characters")
    assert response.status_code == 401

    response = await client.post("/api/v1/characters", json=character_payload())
    assert response.status_code == 401

    response = await client.post("/api/v1/rules/ability-scores/roll")
    assert response.status_code == 401


async def test_create_and_list_character(client: AsyncClient) -> None:
    await register_and_login(client, "hero@example.com")

    response = await client.post("/api/v1/characters", json=character_payload())
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["name"] == "Ariel"
    assert created["id"]
    assert "password_hash" not in created

    response = await client.get("/api/v1/characters")
    assert response.status_code == 200
    characters = response.json()
    assert len(characters) == 1
    assert characters[0]["id"] == created["id"]


async def test_get_update_and_delete_character(client: AsyncClient) -> None:
    await register_and_login(client, "hero@example.com")
    created = (
        await client.post("/api/v1/characters", json=character_payload())
    ).json()
    character_id = created["id"]

    response = await client.get(f"/api/v1/characters/{character_id}")
    assert response.status_code == 200
    assert response.json()["name"] == "Ariel"

    response = await client.patch(
        f"/api/v1/characters/{character_id}",
        json={"name": "Ariel the Brave"},
    )
    assert response.status_code == 200
    updated = response.json()
    assert updated["name"] == "Ariel the Brave"
    assert updated["current_hp"] == created["current_hp"]

    response = await client.patch(
        f"/api/v1/characters/{character_id}",
        json={"current_hp": 5},
    )
    assert response.status_code == 422

    response = await client.delete(f"/api/v1/characters/{character_id}")
    assert response.status_code == 204

    response = await client.get(f"/api/v1/characters/{character_id}")
    assert response.status_code == 404


async def test_user_cannot_access_another_users_character(
    client: AsyncClient,
) -> None:
    await register_and_login(client, "owner@example.com")
    created = (
        await client.post("/api/v1/characters", json=character_payload())
    ).json()
    character_id = created["id"]

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as other_client:
        await register_and_login(other_client, "stranger@example.com")

        response = await other_client.get(f"/api/v1/characters/{character_id}")
        assert response.status_code == 404

        response = await other_client.patch(
            f"/api/v1/characters/{character_id}",
            json={"name": "Stolen"},
        )
        assert response.status_code == 404

        response = await other_client.delete(f"/api/v1/characters/{character_id}")
        assert response.status_code == 404


async def test_character_validation(client: AsyncClient) -> None:
    await register_and_login(client, "hero@example.com")

    payload = character_payload()
    payload["level"] = 21
    response = await client.post("/api/v1/characters", json=payload)
    assert response.status_code == 422

    payload = character_payload()
    payload["strength"] = 0
    response = await client.post("/api/v1/characters", json=payload)
    assert response.status_code == 422

    payload = character_payload()
    payload["current_hp"] = -1
    response = await client.post("/api/v1/characters", json=payload)
    assert response.status_code == 422


async def test_character_rules_derive_server_values(client: AsyncClient) -> None:
    await register_and_login(client, "rules@example.com")

    payload = character_payload()
    payload["max_hp"] = 999
    payload["armor_class"] = 99
    payload["speed"] = 99

    response = await client.post("/api/v1/characters", json=payload)
    assert response.status_code == 201, response.text
    created = response.json()

    assert created["max_hp"] == 7
    assert created["armor_class"] == 12
    assert created["speed"] == 30
    assert created["data"]["ability_modifiers"]["intelligence"] == 3
    assert created["data"]["proficiency_bonus"] == 2
    assert created["data"]["skill_proficiencies"] == ["Arcana", "History"]
    assert created["data"]["skill_modifiers"]["Arcana"] == 5
    assert created["data"]["passive_perception"] == 10
    assert created["data"]["darkvision"] == 60

    response = await client.patch(
        f"/api/v1/characters/{created['id']}",
        json={"level": 5},
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["data"]["proficiency_bonus"] == 3
    assert updated["max_hp"] == 27

    response = await client.patch(
        f"/api/v1/characters/{created['id']}",
        json={"species": "Dwarf"},
    )
    assert response.status_code == 200, response.text
    dwarf = response.json()
    assert dwarf["speed"] == 30
    assert dwarf["data"]["darkvision"] == 120


async def test_character_rejects_invalid_srd_options(client: AsyncClient) -> None:
    await register_and_login(client, "rules@example.com")

    payload = character_payload()
    payload["species"] = "Klingon"
    response = await client.post("/api/v1/characters", json=payload)
    assert response.status_code == 422

    payload = character_payload()
    payload["data"] = {"skills": ["Stealth"]}
    response = await client.post("/api/v1/characters", json=payload)
    assert response.status_code == 422

    payload = character_payload()
    payload["current_hp"] = 8
    response = await client.post("/api/v1/characters", json=payload)
    assert response.status_code == 422


async def test_character_options_catalog(client: AsyncClient) -> None:
    await register_and_login(client, "rules@example.com")
    response = await client.get("/api/v1/rules/character-options")
    assert response.status_code == 200
    options = response.json()
    assert any(species["name"] == "Elf" for species in options["species"])
    assert any(item["name"] == "Wizard" for item in options["classes"])
    assert any(item["name"] == "Sage" for item in options["backgrounds"])

    species = {item["name"]: item for item in options["species"]}
    assert set(species) == {
        "Dragonborn",
        "Dwarf",
        "Elf",
        "Gnome",
        "Goliath",
        "Halfling",
        "Human",
        "Orc",
        "Tiefling",
    }
    assert species["Elf"]["speed"] == 30
    assert species["Elf"]["darkvision"] == 60
    assert species["Dwarf"]["darkvision"] == 120
    assert species["Human"]["darkvision"] == 0

    generation = options["ability_generation"]
    assert generation["score_range"] == {"min": 3, "max": 18}
    methods = {method["key"]: method for method in generation["methods"]}
    assert set(methods) == {
        "manual",
        "standard_array",
        "point_buy",
        "roll_4d6",
    }
    assert methods["standard_array"]["values"] == [15, 14, 13, 12, 10, 8]
    assert methods["point_buy"]["budget"] == 27
    assert methods["point_buy"]["costs"]["8"] == 0
    assert methods["point_buy"]["costs"]["15"] == 9
    assert methods["roll_4d6"]["dice"] == {
        "count": 4,
        "sides": 6,
        "drop_lowest": 1,
    }

    backgrounds = {item["name"]: item for item in options["backgrounds"]}
    assert backgrounds["Sage"]["ability_scores"] == [
        "constitution",
        "intelligence",
        "wisdom",
    ]
    bonus = options["background_ability_bonus"]
    assert bonus["max_score"] == 20
    assert bonus["modes"] == [
        {"key": "two_one", "label": "+2 / +1", "values": [2, 1]},
        {"key": "one_one_one", "label": "+1 / +1 / +1", "values": [1, 1, 1]},
    ]


async def test_roll_ability_scores(
    client: AsyncClient,
    roll_generator: FixedRollGenerator,
) -> None:
    await register_and_login(client, "rules@example.com")

    response = await client.post("/api/v1/rules/ability-scores/roll")
    assert response.status_code == 200
    body = response.json()
    assert body["method"] == "roll_4d6"
    assert set(body["scores"]) == {
        "strength",
        "dexterity",
        "constitution",
        "intelligence",
        "wisdom",
        "charisma",
    }
    assert all(score == 12 for score in body["scores"].values())


async def test_character_class_skill_limit_excludes_background_skills(
    client: AsyncClient,
) -> None:
    await register_and_login(client, "rules@example.com")

    payload = character_payload()
    payload["data"] = {
        "skills": ["Arcana", "History", "Insight", "Investigation"]
    }
    response = await client.post("/api/v1/characters", json=payload)
    assert response.status_code == 201, response.text

    payload = character_payload()
    payload["data"] = {
        "skills": ["Arcana", "History", "Insight", "Investigation", "Medicine"]
    }
    response = await client.post("/api/v1/characters", json=payload)
    assert response.status_code == 422


async def test_standard_array_ability_scores(client: AsyncClient) -> None:
    await register_and_login(client, "rules@example.com")

    payload = character_payload()
    payload["ability_score_method"] = "standard_array"
    payload.update(
        {
            "strength": 8,
            "dexterity": 10,
            "constitution": 14,
            "intelligence": 16,
            "wisdom": 14,
            "charisma": 13,
        }
    )
    response = await client.post("/api/v1/characters", json=payload)
    assert response.status_code == 201, response.text
    assert response.json()["data"]["ability_score_method"] == "standard_array"

    payload = character_payload()
    payload["ability_score_method"] = "standard_array"
    payload.update(
        {
            "strength": 9,
            "dexterity": 10,
            "constitution": 14,
            "intelligence": 16,
            "wisdom": 14,
            "charisma": 13,
        }
    )
    response = await client.post("/api/v1/characters", json=payload)
    assert response.status_code == 422


async def test_point_buy_ability_scores(client: AsyncClient) -> None:
    await register_and_login(client, "rules@example.com")

    payload = character_payload()
    payload["ability_score_method"] = "point_buy"
    payload.update(
        {
            "strength": 15,
            "dexterity": 15,
            "constitution": 17,
            "intelligence": 9,
            "wisdom": 8,
            "charisma": 8,
        }
    )
    response = await client.post("/api/v1/characters", json=payload)
    assert response.status_code == 201, response.text
    assert response.json()["data"]["ability_score_method"] == "point_buy"

    payload = character_payload()
    payload["ability_score_method"] = "point_buy"
    payload.update(
        {
            "strength": 15,
            "dexterity": 15,
            "constitution": 17,
            "intelligence": 16,
            "wisdom": 8,
            "charisma": 8,
        }
    )
    response = await client.post("/api/v1/characters", json=payload)
    assert response.status_code == 422

    payload = character_payload()
    payload["ability_score_method"] = "point_buy"
    payload.update(
        {
            "strength": 16,
            "dexterity": 14,
            "constitution": 10,
            "intelligence": 10,
            "wisdom": 8,
            "charisma": 8,
        }
    )
    response = await client.post("/api/v1/characters", json=payload)
    assert response.status_code == 422


async def test_character_derives_combat_data_keys(client: AsyncClient) -> None:
    await register_and_login(client, "combat-data@example.com")

    created = (
        await client.post("/api/v1/characters", json=character_payload())
    ).json()
    data = created["data"]
    assert data["hit_dice"] == {"die": 6, "total": 1, "remaining": 1}
    assert data["spell_slots"] == {
        "progression": "full",
        "slots": {"1": {"total": 2, "remaining": 2}},
    }
    assert data["death_saves"] == {
        "successes": 0,
        "failures": 0,
        "stable": False,
        "dead": False,
    }
    assert data["concentration"] is None

    barbarian = character_payload("Conan")
    barbarian["character_class"] = "Barbarian"
    barbarian["background"] = "Soldier"
    barbarian["background_ability_bonus"] = {"strength": 2, "dexterity": 1}
    barbarian["data"] = {"skill_proficiencies": ["Athletics", "Survival"]}
    created_barbarian = (
        await client.post("/api/v1/characters", json=barbarian)
    ).json()
    assert "data" in created_barbarian, created_barbarian
    barbarian_data = created_barbarian["data"]
    assert barbarian_data["hit_dice"] == {"die": 12, "total": 1, "remaining": 1}
    assert barbarian_data["spell_slots"] is None


async def test_level_up_extends_slots_and_hit_dice(client: AsyncClient) -> None:
    await register_and_login(client, "level-up@example.com")
    created = (
        await client.post("/api/v1/characters", json=character_payload())
    ).json()
    url = f"/api/v1/characters/{created['id']}"

    response = await client.patch(url, json={"level": 2})
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["hit_dice"] == {"die": 6, "total": 2, "remaining": 1}
    assert data["spell_slots"]["slots"]["1"] == {"total": 3, "remaining": 3}

    response = await client.patch(url, json={"character_class": "Warlock"})
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["spell_slots"]["progression"] == "warlock"
    assert data["spell_slots"]["total"] == 2
    assert data["spell_slots"]["remaining"] == 2
    assert data["spell_slots"]["slot_level"] == 1
