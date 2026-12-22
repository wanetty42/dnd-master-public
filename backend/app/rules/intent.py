from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from app.rules.character_options import SKILL_ABILITIES

IntentKind = Literal[
    "check",
    "passive",
    "ambiguous",
    "mechanic_deferred",
    "attack",
    "cast",
    "rest",
    "death_save",
    "ability",
]

ABILITY_ACTION_KEYS = (
    "rage",
    "rage_end",
    "dodge",
    "second_wind",
    "lay_on_hands",
    "divine_spark",
    "turn_undead",
    "channel_divinity",
    "flurry",
    "step_of_the_wind",
    "stunning_strike",
    "bardic_inspiration",
    "magical_cunning",
    "sorcery_conversion",
)

SKILL_CATEGORIES: dict[str, str] = {
    "Acrobatics": "physical",
    "Animal Handling": "social",
    "Arcana": "investigative",
    "Athletics": "physical",
    "Deception": "social",
    "History": "investigative",
    "Insight": "investigative",
    "Intimidation": "social",
    "Investigation": "investigative",
    "Medicine": "investigative",
    "Nature": "investigative",
    "Perception": "investigative",
    "Performance": "social",
    "Persuasion": "social",
    "Religion": "investigative",
    "Sleight of Hand": "physical",
    "Stealth": "physical",
    "Survival": "investigative",
}

ABILITY_CATEGORIES: dict[str, str] = {
    "strength": "physical",
    "dexterity": "physical",
    "constitution": "physical",
    "intelligence": "investigative",
    "wisdom": "investigative",
    "charisma": "social",
}

TOOL_ABILITIES: dict[str, str] = {
    "Thieves' Tools": "dexterity",
    "Herbalism Kit": "wisdom",
    "Calligrapher's Supplies": "dexterity",
}

TOOL_SKILLS: dict[str, str] = {
    "Thieves' Tools": "Sleight of Hand",
    "Herbalism Kit": "Medicine",
}

TOOL_CATEGORIES: dict[str, str] = {
    "Thieves' Tools": "physical",
    "Herbalism Kit": "investigative",
    "Calligrapher's Supplies": "investigative",
}


@dataclass(frozen=True)
class TurnIntent:
    kind: IntentKind
    ability: str | None = None
    skill: str | None = None
    tool: str | None = None
    category: str | None = None
    check_key: str | None = None
    contest: bool = False
    ambiguous_reason: str | None = None
    rest_kind: str | None = None
    slot_level: int | None = None
    hit_dice_count: int | None = None
    ability_key: str | None = None
    amount: int | None = None
    ability_mode: str | None = None
    stunning_strike: bool = False
    weapon_grip: str | None = None


from app.rules.intent_patterns import (
    _ABILITY_ACTION_PATTERNS,
    _ABILITY_WORDS,
    _AMBIGUOUS,
    _COMBAT,
    _DEATH_SAVE,
    _DIVINE_SPARK_DAMAGE_RE,
    _DIVINE_SPARK_HEAL_RE,
    _EXPLICIT_CHECK_CONTEXT,
    _EXPLICIT_SAVE,
    _GRIP_ONE_HANDED_RE,
    _GRIP_TWO_HANDED_RE,
    _HIDE_ACTION,
    _HIT_DICE_COUNT_RE,
    _HIT_DICE_WORDS,
    _LAY_ON_HANDS_AMOUNT_RE,
    _MAGIC,
    _NEGATED_CHECK,
    _PASSIVE,
    _REST_ACTION,
    _REST_LONG,
    _REST_SHORT,
    _SKILL_ACTION_PATTERNS,
    _SKILL_NAME_PATTERNS,
    _SLOT_LEVEL_RE,
    _SLOT_LEVEL_WORDS,
    _SOCIAL_ACTIVE_FORMS,
    _SOCIAL_ATTEMPT,
    _SOCIAL_INFINITIVE_FORMS,
    _SORCERY_SLOT_TO_POINTS_RE,
    _STUNNING_STRIKE_RE,
    _TOOL_ALIASES,
)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.casefold().replace("ё", "е")).strip()


def _check_intent(
    *,
    ability: str | None = None,
    skill: str | None = None,
    tool: str | None = None,
    category: str | None = None,
    check_key: str | None = None,
    contest: bool = False,
) -> TurnIntent:
    if skill is not None:
        ability = SKILL_ABILITIES[skill]
        category = category or SKILL_CATEGORIES.get(skill)
        check_key = check_key or f"skill:{skill}"
    elif tool is not None:
        ability = ability or TOOL_ABILITIES.get(tool, "dexterity")
        category = category or TOOL_CATEGORIES.get(tool, "physical")
        check_key = check_key or f"tool:{tool}"
    elif ability is not None:
        category = category or ABILITY_CATEGORIES.get(ability)
        check_key = check_key or f"ability:{ability}"
    return TurnIntent(
        kind="check",
        ability=ability,
        skill=skill,
        tool=tool,
        category=category,
        check_key=check_key,
        contest=contest,
    )


def _detect_save(normalized: str) -> TurnIntent | None:
    if _EXPLICIT_SAVE.search(normalized) is None:
        return None
    abilities = [
        ability
        for ability, pattern in _ABILITY_WORDS
        if pattern.search(normalized)
    ]
    unique = list(dict.fromkeys(abilities))
    if len(unique) == 1:
        ability = unique[0]
        return _check_intent(
            ability=ability,
            check_key=f"save:{ability}",
            category=ABILITY_CATEGORIES.get(ability),
        )
    if not unique:
        return TurnIntent(
            kind="ambiguous",
            ambiguous_reason="не указано, какой спасбросок требуется",
        )
    return TurnIntent(
        kind="ambiguous",
        ambiguous_reason="указано несколько спасбросков",
    )


def _detect_tools(
    normalized: str,
    character_data: dict | None,
) -> list[str]:
    tools: list[str] = []
    for tool, pattern in _TOOL_ALIASES:
        if pattern.search(normalized) and tool not in tools:
            tools.append(tool)
    if isinstance(character_data, dict):
        passive_effects = character_data.get("passive_effects") or {}
        for raw_tool in passive_effects.get("tool_proficiencies") or []:
            if not isinstance(raw_tool, str):
                continue
            tool = raw_tool.strip()
            if (
                not tool
                or tool.casefold() == "none"
                or tool.casefold().startswith("choose")
            ):
                continue
            if tool not in tools and tool.casefold() in normalized:
                tools.append(tool)
    return tools


def _detect_skills_from_names(normalized: str) -> list[str]:
    return [
        skill
        for skill, pattern in _SKILL_NAME_PATTERNS.items()
        if pattern.search(normalized)
    ]


def _detect_abilities(normalized: str) -> list[str]:
    return [
        ability
        for ability, pattern in _ABILITY_WORDS
        if pattern.search(normalized)
    ]


def _detect_social(normalized: str) -> str | None:
    for skill, pattern in _SOCIAL_ACTIVE_FORMS:
        if pattern.search(normalized):
            return skill
    if _SOCIAL_ATTEMPT.search(normalized) is None:
        return None
    for skill, pattern in _SOCIAL_INFINITIVE_FORMS:
        if pattern.search(normalized):
            return skill
    return None


def _detect_explicit_check(
    normalized: str,
    character_data: dict | None,
) -> TurnIntent | None:
    if _EXPLICIT_CHECK_CONTEXT.search(normalized) is None:
        return None
    skills = list(dict.fromkeys(_detect_skills_from_names(normalized)))
    tools = list(dict.fromkeys(_detect_tools(normalized, character_data)))
    abilities = list(dict.fromkeys(_detect_abilities(normalized)))

    if len(skills) == 1:
        ability = SKILL_ABILITIES[skills[0]]
        abilities = [item for item in abilities if item != ability]
        if tools:
            return TurnIntent(
                kind="ambiguous",
                ambiguous_reason="несколько возможных проверок",
            )
        if abilities:
            return TurnIntent(
                kind="ambiguous",
                ambiguous_reason="несколько возможных проверок",
            )
        return _check_intent(skill=skills[0])
    if len(skills) > 1:
        return TurnIntent(
            kind="ambiguous",
            ambiguous_reason="несколько возможных проверок",
        )
    if tools:
        if len(tools) > 1 or abilities:
            return TurnIntent(
                kind="ambiguous",
                ambiguous_reason="несколько возможных проверок",
            )
        tool = tools[0]
        return _check_intent(
            tool=tool,
            ability=TOOL_ABILITIES.get(tool, "dexterity"),
        )
    if len(abilities) == 1:
        ability = abilities[0]
        return _check_intent(
            ability=ability,
            check_key=f"ability:{ability}",
            category=ABILITY_CATEGORIES.get(ability),
        )
    if len(abilities) > 1:
        return TurnIntent(
            kind="ambiguous",
            ambiguous_reason="несколько возможных проверок",
        )
    return None


def _detect_action_checks(
    normalized: str,
    character_data: dict | None,
) -> tuple[list[TurnIntent], bool]:
    intents: list[TurnIntent] = []
    hide_matches = _HIDE_ACTION.search(normalized) is not None
    for skill, pattern in _SKILL_ACTION_PATTERNS.items():
        if pattern.search(normalized) is None:
            continue
        if skill == "Stealth" and hide_matches:
            continue
        if skill in {"Investigation", "Perception"}:
            key = "action:search_hidden"
        else:
            key = f"skill:{skill}"
        intents.append(_check_intent(skill=skill, check_key=key))
    if hide_matches:
        intents.append(
            _check_intent(
                skill="Stealth",
                check_key="action:hide",
                contest=True,
            )
        )
    social = _detect_social(normalized)
    if social is not None:
        intents.append(_check_intent(skill=social))
    tools = list(dict.fromkeys(_detect_tools(normalized, character_data)))
    for tool in tools:
        intents.append(_check_intent(tool=tool))
    return intents, hide_matches


def _unique_check_intents(intents: list[TurnIntent]) -> list[TurnIntent]:
    unique: dict[tuple, TurnIntent] = {}
    for intent in intents:
        key = (
            intent.check_key,
            intent.skill,
            intent.tool,
            intent.ability,
        )
        unique.setdefault(key, intent)
    return list(unique.values())


def _detect_slot_level(normalized: str) -> tuple[int | None, str | None]:
    """Уровень объявленной ячейки и причина конфликта, если он есть."""
    levels: list[int] = []
    for match in _SLOT_LEVEL_RE.finditer(normalized):
        digits = match.group(1)
        if digits is not None:
            levels.append(int(digits))
        else:
            levels.append(_SLOT_LEVEL_WORDS[match.group(2)])
    unique = list(dict.fromkeys(levels))
    if any(level < 1 or level > 9 for level in unique):
        return None, "указан недопустимый уровень ячейки"
    if len(unique) > 1:
        return None, "указано несколько уровней ячеек"
    if not unique:
        return None, None
    return unique[0], None


def _detect_hit_dice_count(normalized: str) -> tuple[int | None, str | None]:
    """Число костей хитов на короткий отдых и причина конфликта."""
    counts: list[int] = []
    for match in _HIT_DICE_COUNT_RE.finditer(normalized):
        token = match.group(1)
        if token.isdigit():
            counts.append(int(token))
        else:
            counts.append(_HIT_DICE_WORDS[token])
    unique = list(dict.fromkeys(counts))
    if any(count < 1 for count in unique):
        return None, "указано некорректное число костей хитов"
    if len(unique) > 1:
        return None, "указано несколько чисел костей хитов"
    if not unique:
        return None, None
    return unique[0], None


def _detect_weapon_grip(normalized: str) -> tuple[str | None, str | None]:
    one_handed = _GRIP_ONE_HANDED_RE.search(normalized) is not None
    two_handed = _GRIP_TWO_HANDED_RE.search(normalized) is not None
    if one_handed and two_handed:
        return None, "указано противоречивое указание хвата оружия"
    if one_handed:
        return "one_handed", None
    if two_handed:
        return "two_handed", None
    return None, None


def _detect_ability_action(normalized: str) -> TurnIntent | None:
    """Классовые способности как действия хода.

    Паттерны стоят раньше боевых и магических ключей, чтобы «бонусное
    действие» не уходило в нераспознанный ход. Несколько совпавших
    способностей — уточняющий вопрос."""
    matches = [
        key for key, pattern in _ABILITY_ACTION_PATTERNS
        if pattern.search(normalized)
    ]
    unique = list(dict.fromkeys(matches))
    if not unique:
        return None
    if "channel_divinity" in unique:
        specific = [
            key
            for key in unique
            if key in ("turn_undead", "divine_spark")
        ]
        if not specific:
            return TurnIntent(
                kind="ambiguous",
                category="combat",
                ambiguous_reason=(
                    "уточни способность божественного канала: "
                    "изгнание нежити или божественная искра"
                ),
            )
        unique = specific
    if len(unique) > 1:
        return TurnIntent(
            kind="ambiguous",
            category="combat",
            ambiguous_reason="указано несколько способностей одновременно",
        )
    ability_key = unique[0]
    amount: int | None = None
    ability_mode: str | None = None
    if ability_key == "lay_on_hands":
        amounts: list[int] = []
        for match in _LAY_ON_HANDS_AMOUNT_RE.finditer(normalized):
            token = match.group(1)
            if token.isdigit():
                amounts.append(int(token))
            else:
                amounts.append(_HIT_DICE_WORDS[token])
        unique_amounts = list(dict.fromkeys(amounts))
        if any(value < 1 for value in unique_amounts):
            return TurnIntent(
                kind="ambiguous",
                category="combat",
                ambiguous_reason="указано некорректное число хитов",
            )
        if len(unique_amounts) > 1:
            return TurnIntent(
                kind="ambiguous",
                category="combat",
                ambiguous_reason="указано несколько чисел хитов",
            )
        if unique_amounts:
            amount = unique_amounts[0]
    elif ability_key == "divine_spark":
        heal = bool(_DIVINE_SPARK_HEAL_RE.search(normalized))
        damage = bool(_DIVINE_SPARK_DAMAGE_RE.search(normalized))
        if heal == damage:
            return TurnIntent(
                kind="ambiguous",
                category="combat",
                ambiguous_reason=(
                    "уточни, божественная искра лечит или наносит урон"
                ),
            )
        ability_mode = "heal" if heal else "damage"
    elif ability_key == "sorcery_conversion":
        slot_level, level_conflict = _detect_slot_level(normalized)
        if level_conflict is not None:
            return TurnIntent(
                kind="ambiguous",
                category="combat",
                ambiguous_reason=level_conflict,
            )
        if slot_level is None:
            return TurnIntent(
                kind="ambiguous",
                category="combat",
                ambiguous_reason="укажи уровень ячейки для конвертации",
            )
        if slot_level < 1 or slot_level > 5:
            return TurnIntent(
                kind="ambiguous",
                category="combat",
                ambiguous_reason=(
                    "конвертация чародейства доступна для ячеек 1–5 уровня"
                ),
            )
        amount = slot_level
        ability_mode = (
            "points_from_slot"
            if _SORCERY_SLOT_TO_POINTS_RE.search(normalized)
            else "slot_from_points"
        )
    return TurnIntent(
        kind="ability",
        category="combat",
        ability_key=ability_key,
        amount=amount,
        ability_mode=ability_mode,
    )


def detect_turn_intent(
    text: str,
    character_data: dict | None = None,
) -> TurnIntent:
    normalized = _normalize(text)
    if not normalized:
        return TurnIntent(kind="passive")
    if _NEGATED_CHECK.search(normalized):
        return TurnIntent(kind="passive")

    if _DEATH_SAVE.search(normalized):
        return TurnIntent(
            kind="death_save",
            category="combat",
        )

    save_intent = _detect_save(normalized)
    if save_intent is not None:
        return save_intent

    ability_action = _detect_ability_action(normalized)
    if ability_action is not None:
        return ability_action

    explicit = _detect_explicit_check(normalized, character_data)
    if explicit is not None:
        return explicit

    action_intents, _ = _detect_action_checks(
        normalized,
        character_data,
    )
    action_intents = _unique_check_intents(action_intents)
    if len(action_intents) > 1:
        skills = {intent.skill for intent in action_intents if intent.skill}
        tools = {intent.tool for intent in action_intents if intent.tool}
        if len(skills) == 1 and len(tools) == 1:
            skill = next(iter(skills))
            tool = next(iter(tools))
            if TOOL_SKILLS.get(tool) == skill:
                tool_intent = next(
                    intent for intent in action_intents if intent.tool
                )
                return tool_intent
        return TurnIntent(
            kind="ambiguous",
            ambiguous_reason="несколько возможных проверок",
        )
    if len(action_intents) == 1:
        return action_intents[0]

    if _REST_ACTION.search(normalized):
        if _REST_LONG.search(normalized):
            return TurnIntent(kind="rest", category="combat", rest_kind="long")
        if _REST_SHORT.search(normalized):
            dice_count, dice_conflict = _detect_hit_dice_count(normalized)
            if dice_conflict is not None:
                return TurnIntent(
                    kind="ambiguous",
                    category="combat",
                    ambiguous_reason=dice_conflict,
                )
            return TurnIntent(
                kind="rest",
                category="combat",
                rest_kind="short",
                hit_dice_count=dice_count,
            )
        return TurnIntent(
            kind="ambiguous",
            category="combat",
            ambiguous_reason="не уточнено, какой отдых: короткий или долгий",
        )
    if _COMBAT.search(normalized):
        weapon_grip, grip_conflict = _detect_weapon_grip(normalized)
        if grip_conflict is not None:
            return TurnIntent(
                kind="ambiguous",
                category="combat",
                ambiguous_reason=grip_conflict,
            )
        return TurnIntent(
            kind="attack",
            category="combat",
            ambiguous_reason=None,
            stunning_strike=bool(_STUNNING_STRIKE_RE.search(normalized)),
            weapon_grip=weapon_grip,
        )
    if _MAGIC.search(normalized):
        slot_level, slot_conflict = _detect_slot_level(normalized)
        if slot_conflict is not None:
            return TurnIntent(
                kind="ambiguous",
                category="magic",
                ambiguous_reason=slot_conflict,
            )
        return TurnIntent(
            kind="cast",
            category="magic",
            slot_level=slot_level,
        )
    if _AMBIGUOUS.search(normalized):
        return TurnIntent(
            kind="ambiguous",
            ambiguous_reason="не уточнено, что именно искать",
        )
    if _PASSIVE.search(normalized):
        return TurnIntent(kind="passive")
    return TurnIntent(kind="passive")
