from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.rules.character_options import CharacterRulesError
from app.rules.combat import (
    apply_damage,
    apply_heal,
    attack_outcome,
    concentration_save_dc,
    grant_temp_hp,
    initiative_order_entry,
    monster_action_candidates,
    monster_best_attack,
    monster_save_action,
    parse_dice_expression,
    resolve_concentration_save,
    resolve_death_save,
    roll_damage,
    scaled_cantrip_dice,
    sort_initiative_order,
    upcast_bonus_expression,
)
from app.rules.combat_events import (
    AttackEvent,
)
from app.rules.conditions import (
    aggregate_flags,
    effective_speed,
    tick_durations,
)
from app.rules.rests import resolve_long_rest, resolve_short_rest
from app.services.combat import (
    _execute_attack,
    _prepare_attack,
    _TurnAttackState,
    attack_candidates,
)
from tests.fakes import FixedRollGenerator


class SeqRolls:
    def __init__(self, values: list[int]) -> None:
        self.values = list(values)

    def roll_die(self, sides: int) -> int:
        return self.values.pop(0)


def test_parse_dice_expression() -> None:
    assert parse_dice_expression("2d6") == (2, 6, 0)
    assert parse_dice_expression("2d6 + 5") == (2, 6, 5)
    assert parse_dice_expression("1d8-2") == (1, 8, -2)
    with pytest.raises(CharacterRulesError):
        parse_dice_expression("d6")
    with pytest.raises(CharacterRulesError):
        parse_dice_expression("2d1")
    with pytest.raises(CharacterRulesError):
        parse_dice_expression("0d6")


def test_roll_damage_and_critical() -> None:
    generator = SeqRolls([3, 4])
    roll = roll_damage(generator, "2d6+1")
    assert roll.amount == 8
    assert roll.critical is False

    generator = SeqRolls([3, 4, 3, 4])
    roll = roll_damage(generator, "2d6+1", critical=True)
    assert roll.amount == 15
    assert roll.critical is True


def test_attack_candidates_mark_manual_and_unarmed_non_weapons() -> None:
    character = SimpleNamespace(
        name="Ariel",
        level=5,
        strength=16,
        dexterity=14,
        intelligence=10,
        wisdom=10,
        charisma=10,
        data={
            "ability_modifiers": {
                "strength": 3,
                "dexterity": 2,
                "intelligence": 0,
                "wisdom": 0,
                "charisma": 0,
            },
            "proficiency_bonus": 3,
            "passive_effects": {
                "feat_effects": {"ranged_weapon_attack_bonus": 2}
            },
            "class_resources": {"martial_arts": {"die": "1d8"}},
        },
    )
    manual = SimpleNamespace(
        name="Кинжал", attack_bonus=5, damage="1d4+3 Piercing"
    )
    candidates = attack_candidates(character, [], [], [manual])
    by_name = {item["name"]: item for item in candidates}
    assert by_name["Кинжал"]["attack_bonus"] == 5
    assert by_name["Кинжал"]["is_weapon"] is False
    assert by_name["Кинжал"]["applied_feats"] == []
    assert by_name["Безоружный удар"]["attack_bonus"] == 5
    assert by_name["Безоружный удар"]["is_weapon"] is False
    assert by_name["Безоружный удар"]["applied_feats"] == []


def _rogue_character(
    *,
    character_class: str = "Rogue",
    dice: str = "2d6",
    feat_effects: dict | None = None,
    rage: dict | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        name="Rogue",
        character_class=character_class,
        data={
            "class_resources": {"sneak_attack": {"dice": dice}},
            "passive_effects": {"feat_effects": feat_effects or {}},
            "rage": rage,
        },
    )


def _sneak_creature() -> dict:
    return {
        "name": "Гоблин",
        "hp": 100,
        "max_hp": 100,
        "temp_hp": 0,
        "is_monster": True,
        "conditions": {},
        "ac": 10,
    }


def _sneak_attack(
    *,
    name: str = "Dagger",
    damage: str = "1d4 Piercing",
    ability: str = "dexterity",
    ranged: bool = False,
    traits: list[str] | None = None,
    is_weapon: bool = True,
    kind: str = "weapon",
) -> dict:
    return {
        "name": name,
        "attack_bonus": 5,
        "damage": damage,
        "ability": ability,
        "kind": kind,
        "ranged": ranged,
        "is_weapon": is_weapon,
        "weapon_traits": list(traits if traits is not None else ["Finesse"]),
        "versatile_damage": None,
        "applied_feats": [],
    }


def _run_sneak_strike(
    character: SimpleNamespace,
    generator: FixedRollGenerator,
    turn_state: _TurnAttackState | None,
    *,
    flags: dict | None = None,
    effects: dict | None = None,
    attack: dict | None = None,
    sneak_attack_dice: str | None = "2d6",
    die_minimum: int | None = None,
    creature: dict | None = None,
    state: dict | None = None,
) -> tuple[dict, list]:
    chosen_attack = attack or _sneak_attack()
    if state is None:
        state = {"creatures": {"goblin-1": creature or _sneak_creature()}}
    events: list = []
    _execute_attack(
        character,
        attack=chosen_attack,
        creature_id="goblin-1",
        creature=state["creatures"]["goblin-1"],
        state=state,
        generator=generator,
        events=events,
        character_flags=flags,
        effects=effects,
        die_minimum=die_minimum,
        is_weapon=chosen_attack.get("is_weapon") is True,
        sneak_attack_dice=sneak_attack_dice,
        turn_state=turn_state,
    )
    return state, events


def _attack_event(events: list) -> AttackEvent:
    return next(event for event in events if isinstance(event, AttackEvent))


def test_prepare_attack_sneak_suitability() -> None:
    state = {"creatures": {"goblin-1": _sneak_creature()}}

    def prepared_dice(
        attack: dict,
        *,
        character_class: str = "Rogue",
        dice: str = "2d6",
    ) -> str | None:
        prepared, reason = _prepare_attack(
            "атакую гоблина",
            attacks=[attack],
            state=state,
            monsters=[],
            character=_rogue_character(
                character_class=character_class, dice=dice
            ),
        )
        assert reason is None
        assert prepared is not None
        return prepared.sneak_attack_dice

    assert prepared_dice(_sneak_attack(ability="strength")) == "2d6"
    assert prepared_dice(_sneak_attack(ability="dexterity")) == "2d6"
    assert (
        prepared_dice(
            _sneak_attack(
                name="Shortbow",
                damage="1d6 Piercing",
                ability="dexterity",
                ranged=True,
                traits=["Two-Handed"],
            )
        )
        == "2d6"
    )
    assert (
        prepared_dice(_sneak_attack(traits=[]))
        is None
    )
    assert (
        prepared_dice(
            _sneak_attack(
                name="Fire Bolt",
                damage="1d10 Fire",
                ranged=True,
                traits=[],
                is_weapon=False,
                kind="spell",
            )
        )
        is None
    )
    assert (
        prepared_dice(_sneak_attack(is_weapon=False, traits=["Finesse"]))
        is None
    )
    assert (
        prepared_dice(_sneak_attack(is_weapon=False, traits=[])) is None
    )
    assert (
        prepared_dice(_sneak_attack(), character_class="Fighter") is None
    )
    assert prepared_dice(_sneak_attack(), dice="99d20") is None
    assert prepared_dice(_sneak_attack(), dice="bad") is None


def test_scaled_cantrip_dice_follows_character_level() -> None:
    structured = {
        "dice": "1d10",
        "type": "Fire",
        "cantrip_scaling": [
            {"level": 5, "dice": "2d10"},
            {"level": 11, "dice": "3d10"},
            {"level": 17, "dice": "4d10"},
        ],
    }
    assert scaled_cantrip_dice(structured, character_level=1) == "1d10"
    assert scaled_cantrip_dice(structured, character_level=4) == "1d10"
    assert scaled_cantrip_dice(structured, character_level=5) == "2d10"
    assert scaled_cantrip_dice(structured, character_level=10) == "2d10"
    assert scaled_cantrip_dice(structured, character_level=11) == "3d10"
    assert scaled_cantrip_dice(structured, character_level=20) == "4d10"
    assert scaled_cantrip_dice({"dice": "3d6"}, character_level=20) == "3d6"
    assert scaled_cantrip_dice({}, character_level=20) == ""
    assert scaled_cantrip_dice(
        {"dice": "1d8", "cantrip_scaling": "broken"},
        character_level=20,
    ) == "1d8"


def test_upcast_bonus_expression_counts_slot_steps() -> None:
    structured = {
        "dice": "3d6",
        "upcast_dice_per_slot": {"dice": "1d6", "above_level": 1},
    }
    assert upcast_bonus_expression(structured, effective_level=1) is None
    assert (
        upcast_bonus_expression(structured, effective_level=0) is None
    )
    assert upcast_bonus_expression(structured, effective_level=2) == "1d6"
    assert upcast_bonus_expression(structured, effective_level=3) == "2d6"
    assert upcast_bonus_expression(structured, effective_level=9) == "8d6"
    assert (
        upcast_bonus_expression({"dice": "2d8"}, effective_level=9) is None
    )
    assert upcast_bonus_expression(
        {
            "upcast_dice_per_slot": {
                "dice": "2d8",
                "above_level": 1,
            }
        },
        effective_level=3,
    ) == "4d8"
    assert upcast_bonus_expression(
        {
            "upcast_dice_per_slot": {
                "dice": "сломано",
                "above_level": 1,
            }
        },
        effective_level=3,
    ) is None
    assert upcast_bonus_expression(
        {
            "upcast_dice_per_slot": {
                "dice": "2d8",
                "above_level": "много",
            }
        },
        effective_level=3,
    ) is None


def test_attack_outcome_natural_rolls() -> None:
    crit = attack_outcome(5, 20, 25)
    assert crit["hit"] is True
    assert crit["critical"] is True

    miss = attack_outcome(5, 1, 2)
    assert miss["hit"] is False

    hit = attack_outcome(5, 10, 15)
    assert hit["hit"] is True
    assert hit["critical"] is False

    miss = attack_outcome(5, 10, 16)
    assert miss["hit"] is False

    monster = attack_outcome(5, 20, 25, critical_on_nat20=False)
    assert monster["hit"] is True
    assert monster["critical"] is False

    with pytest.raises(CharacterRulesError):
        attack_outcome(5, 10, 15, mode="weird")
    with pytest.raises(CharacterRulesError):
        attack_outcome(5, 21, 15)


def test_apply_damage_uses_temp_hp_first() -> None:
    target = {"name": "Ариэль", "hp": 10, "max_hp": 10, "temp_hp": 5}
    updated, event = apply_damage(target, 7, damage_type="Fire")
    assert updated["hp"] == 8
    assert updated["temp_hp"] == 0
    assert event.temp_hp_before == 5
    assert event.knocked_out is False
    assert event.dead is False


def test_heal_and_temp_hp() -> None:
    target = {"name": "Ариэль", "hp": 5, "max_hp": 10}
    updated, event = apply_heal(target, 8)
    assert updated["hp"] == 10
    assert event.amount == 5

    updated, event = grant_temp_hp({"name": "Ариэль", "temp_hp": 3}, 5)
    assert updated["temp_hp"] == 5
    assert event.amount == 2

    updated, event = grant_temp_hp({"name": "Ариэль", "temp_hp": 7}, 3)
    assert updated["temp_hp"] == 7
    assert event.amount == 0

    with pytest.raises(CharacterRulesError):
        grant_temp_hp({"name": "Ариэль", "temp_hp": 0}, 0)


def test_death_save_canon() -> None:
    state, event = resolve_death_save(
        d20=20, successes=2, failures=0, stable=False, dead=False
    )
    assert state == {
        "successes": 0,
        "failures": 0,
        "stable": False,
        "dead": False,
    }
    assert event.outcome == "critical_success"
    assert event.hp_regained == 1

    state, event = resolve_death_save(
        d20=1, successes=0, failures=1, stable=False, dead=False
    )
    assert state["dead"] is True
    assert event.outcome == "critical_failure"

    state, event = resolve_death_save(
        d20=10, successes=2, failures=2, stable=False, dead=False
    )
    assert state["stable"] is True
    assert event.outcome == "stabilized"

    state, event = resolve_death_save(
        d20=9, successes=0, failures=2, stable=False, dead=False
    )
    assert state["dead"] is True
    assert event.outcome == "dead"

    with pytest.raises(CharacterRulesError):
        resolve_death_save(
            d20=10, successes=0, failures=0, stable=True, dead=False
        )


def test_concentration_save() -> None:
    assert concentration_save_dc(10) == 10
    assert concentration_save_dc(22) == 11
    assert concentration_save_dc(100) == 30
    assert resolve_concentration_save(
        d20=10, modifier=3, damage_amount=22
    )
    assert not resolve_concentration_save(
        d20=7, modifier=3, damage_amount=22
    )


def test_monster_best_attack_prefers_strongest_melee() -> None:
    properties = {
        "actions": [
            {
                "name": "Weak Slap",
                "kind": "melee",
                "damage": [{"dice": "1d4", "type": "Bludgeoning"}],
            },
            {
                "name": "Big Axe",
                "kind": "melee",
                "damage": [{"dice": "2d6+3", "type": "Slashing"}],
            },
            {
                "name": "Bow",
                "kind": "ranged",
                "damage": [{"dice": "1d8+2", "type": "Piercing"}],
            },
        ]
    }
    assert monster_best_attack(properties)["name"] == "Big Axe"

    ranged_only = {
        "actions": [
            {
                "name": "Bow",
                "kind": "ranged",
                "damage": [{"dice": "1d8+2", "type": "Piercing"}],
            }
        ]
    }
    assert monster_best_attack(ranged_only)["name"] == "Bow"

    save_only = {
        "actions": [
            {
                "name": "Stare",
                "kind": "save",
                "dc": 14,
                "damage": [{"dice": "3d6", "type": "Psychic"}],
            }
        ]
    }
    assert monster_best_attack(save_only) is None


def test_aggregate_flags_and_speed() -> None:
    effects = {
        "Blinded": {"disadvantage_on": ["attack_roll"], "auto_fail": ["sight_checks"]},
        "Grappled": {"speed_multiplier": 0},
        "Poisoned": {"disadvantage_on": ["ability_checks", "attack_roll"]},
        "Exhaustion": {
            "d20_penalty_per_level": 2,
            "speed_penalty_per_level": 5,
            "death_at_level": 6,
        },
    }
    active = {
        "Blinded": {"source": "X", "level": None, "duration": None, "applied_sequence": 1},
        "Grappled": {"source": "Y", "level": None, "duration": None, "applied_sequence": 2},
        "Poisoned": {"source": "Z", "level": None, "duration": None, "applied_sequence": 3},
        "Exhaustion": {"source": "W", "level": 2, "duration": None, "applied_sequence": 4},
    }
    flags = aggregate_flags(active, effects)
    assert flags["disadvantage_on"] == ["ability_checks", "attack_roll"]
    assert flags["auto_fail"] == ["sight_checks"]
    assert flags["speed_multiplier"] == 0
    assert flags["d20_penalty"] == 4
    assert flags["speed_penalty"] == 10
    assert effective_speed(30, flags) == 0

    only_exhaustion = aggregate_flags(
        {"Exhaustion": {"source": "W", "level": 1}}, effects
    )
    assert effective_speed(30, only_exhaustion) == 25


def test_short_rest_canon() -> None:
    result = resolve_short_rest(
        hp=5,
        max_hp=20,
        hit_dice_remaining=3,
        hit_die=8,
        constitution_modifier=-1,
        dice=[2, 1],
    )
    assert result["hp"] == 7
    assert result["healed"] == 2
    assert result["hit_dice_spent"] == 2
    assert result["hit_dice_remaining"] == 1
    assert result["event"].to_payload()["type"] == "short_rest"

    with pytest.raises(CharacterRulesError):
        resolve_short_rest(
            hp=0,
            max_hp=20,
            hit_dice_remaining=3,
            hit_die=8,
            constitution_modifier=0,
            dice=[5],
        )
    with pytest.raises(CharacterRulesError):
        resolve_short_rest(
            hp=5,
            max_hp=20,
            hit_dice_remaining=1,
            hit_die=8,
            constitution_modifier=0,
            dice=[5, 5],
        )


def test_long_rest_canon() -> None:
    result = resolve_long_rest(
        hp=4,
        max_hp=20,
        hit_dice_total=5,
        temp_hp=6,
    )
    assert result["hp"] == 20
    assert result["hit_dice_remaining"] == 5
    assert result["temp_hp"] == 0
    assert result["event"].temp_hp_removed == 6
    assert result["event"].to_payload()["type"] == "long_rest"

    with pytest.raises(CharacterRulesError):
        resolve_long_rest(hp=0, max_hp=20, hit_dice_total=5, temp_hp=0)


def test_initiative_order_entry_and_sort() -> None:
    character = initiative_order_entry(
        entity_id="character",
        kind="character",
        name="Ariel",
        d20=14,
        bonus=2,
    )
    goblin = initiative_order_entry(
        entity_id="c-1",
        kind="creature",
        name="Гоблин",
        d20=16,
        bonus=2,
    )
    ogre = initiative_order_entry(
        entity_id="c-2",
        kind="creature",
        name="Огр",
        d20=14,
        bonus=3,
    )
    assert character["total"] == 16
    order = sort_initiative_order([character, goblin, ogre])
    assert [entry["name"] for entry in order] == ["Гоблин", "Огр", "Ariel"]

    tied_a = initiative_order_entry(
        entity_id="c-3",
        kind="creature",
        name="Бета",
        d20=10,
        bonus=5,
    )
    tied_b = initiative_order_entry(
        entity_id="c-4",
        kind="creature",
        name="Альфа",
        d20=12,
        bonus=3,
    )
    order = sort_initiative_order([tied_a, tied_b])
    assert [entry["name"] for entry in order] == ["Бета", "Альфа"]

    with pytest.raises(CharacterRulesError):
        initiative_order_entry(
            entity_id="x",
            kind="npc",
            name="X",
            d20=10,
            bonus=0,
        )
    with pytest.raises(CharacterRulesError):
        initiative_order_entry(
            entity_id="x",
            kind="creature",
            name="X",
            d20=21,
            bonus=0,
        )


def test_tick_durations_decrements_and_expires() -> None:
    active = {
        "Frightened": {
            "source": "изгнание нежити",
            "duration": {"kind": "rounds", "rounds": 2},
        },
        "Stunned": {
            "source": "оглушающий удар",
            "duration": {
                "kind": "end_of_next_turn",
                "applied_round": 1,
            },
        },
        "Exhaustion": {"source": "голод", "level": 1, "duration": None},
        "Charmed": {
            "source": "заклинание",
            "duration": {"kind": "combat"},
        },
    }
    updated, removed = tick_durations(active, round_now=1)
    assert removed == []
    assert updated["Frightened"]["duration"] == {
        "kind": "rounds",
        "rounds": 1,
    }
    assert "Stunned" in updated
    assert "Exhaustion" in updated
    assert "Charmed" in updated

    updated, removed = tick_durations(updated, round_now=2)
    assert removed == ["Frightened", "Stunned"]
    assert "Frightened" not in updated
    assert "Stunned" not in updated
    assert "Exhaustion" in updated
    assert "Charmed" in updated


def test_monster_action_candidates_policy() -> None:
    slam = {
        "name": "Slam",
        "kind": "melee",
        "attack_bonus": 5,
        "damage": [{"dice": "1d6+2", "type": "Bludgeoning"}],
    }
    tail = {
        "name": "Tail",
        "kind": "melee",
        "attack_bonus": 6,
        "damage": [{"dice": "2d6", "type": "Slashing"}],
    }
    breath = {
        "name": "Breath",
        "kind": "save",
        "ability": "Dexterity",
        "dc": 13,
        "damage": [{"dice": "4d6", "type": "Acid"}],
        "save_effect": "half",
    }
    properties = {
        "actions": [
            {
                "name": "Multiattack",
                "kind": "multiattack",
                "attacks": [
                    {"name": "Slam", "count": 1},
                    {"name": "Tail", "count": 1},
                ],
            },
            slam,
            tail,
            breath,
        ]
    }
    candidates = monster_action_candidates(properties)
    assert candidates[0] == {"plan": "attacks", "actions": [slam, tail]}
    assert candidates[1] == {"plan": "attack", "action": tail}
    assert candidates[2] == {"plan": "save", "action": breath}

    broken = {
        "actions": [
            {
                "name": "Multiattack",
                "kind": "multiattack",
                "attacks": [{"name": "Missing", "count": 1}],
            },
            slam,
        ]
    }
    assert monster_action_candidates(broken) == [
        {"plan": "attack", "action": slam}
    ]

    save_only = {"actions": [breath]}
    assert monster_action_candidates(save_only) == [
        {"plan": "save", "action": breath}
    ]
    assert monster_best_attack(save_only) is None
    assert monster_save_action(save_only) is breath


