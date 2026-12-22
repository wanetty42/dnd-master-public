from __future__ import annotations

from typing import Any

CONDITION_NAME_RU = {
    "Blinded": "Ослеплён",
    "Charmed": "Очарован",
    "Deafened": "Оглох",
    "Exhaustion": "Истощение",
    "Frightened": "Испуган",
    "Grappled": "Схвачен",
    "Incapacitated": "Недееспособен",
    "Invisible": "Невидим",
    "Paralyzed": "Парализован",
    "Petrified": "Окаменел",
    "Poisoned": "Отравлен",
    "Prone": "Сбит с ног",
    "Restrained": "Обездвижен",
    "Stunned": "Ошеломлён",
    "Unconscious": "Без сознания",
}

CONDITION_EFFECTS = {
    "Blinded": {
        "auto_fail": ["sight_checks"],
        "disadvantage_on": ["attack_roll"],
        "attacks_against_advantage": True,
    },
    "Charmed": {"attack_source_restriction": "charmer"},
    "Deafened": {"auto_fail": ["hearing_checks"]},
    "Exhaustion": {
        "d20_penalty_per_level": 2,
        "speed_penalty_per_level": 5,
        "death_at_level": 6,
    },
    "Frightened": {
        "disadvantage_on": ["ability_checks", "attack_roll"],
    },
    "Grappled": {"speed_multiplier": 0},
    "Incapacitated": {
        "incapacitated": True,
        "no_actions": True,
        "breaks_concentration": True,
    },
    "Invisible": {
        "advantage_on": ["attack_roll"],
        "attacks_against_disadvantage": True,
    },
    "Paralyzed": {
        "incapacitated": True,
        "no_actions": True,
        "breaks_concentration": True,
        "auto_fail": ["str_saves", "dex_saves"],
        "attacks_against_advantage": True,
        "crit_melee_within_5ft": True,
    },
    "Petrified": {
        "incapacitated": True,
        "no_actions": True,
        "breaks_concentration": True,
        "auto_fail": ["str_saves", "dex_saves"],
        "attacks_against_advantage": True,
        "speed_multiplier": 0,
    },
    "Poisoned": {
        "disadvantage_on": ["ability_checks", "attack_roll"],
    },
    "Prone": {
        "disadvantage_on": ["attack_roll"],
        "attacks_against_melee_advantage": True,
        "attacks_against_ranged_disadvantage": True,
    },
    "Restrained": {
        "speed_multiplier": 0,
        "disadvantage_on": ["attack_roll", "saves_dex"],
        "attacks_against_advantage": True,
    },
    "Stunned": {
        "incapacitated": True,
        "no_actions": True,
        "breaks_concentration": True,
        "auto_fail": ["str_saves", "dex_saves"],
        "attacks_against_advantage": True,
    },
    "Unconscious": {
        "incapacitated": True,
        "no_actions": True,
        "unconscious": True,
        "breaks_concentration": True,
        "auto_fail": ["str_saves", "dex_saves"],
        "attacks_against_advantage": True,
        "crit_melee_within_5ft": True,
    },
}

FEAT_METADATA: dict[str, dict[str, Any]] = {
    "Ability Score Improvement": {
        "effects": {"ability_score_improvement": True},
        "deferred_features": [],
    },
    "Alert": {
        "effects": {"initiative_proficiency": True},
        "deferred_features": ["Initiative Swap"],
    },
    "Archery": {
        "effects": {"ranged_weapon_attack_bonus": 2},
        "deferred_features": [],
    },
    "Boon of Combat Prowess": {"effects": {}, "deferred_features": []},
    "Boon of Dimensional Travel": {"effects": {}, "deferred_features": []},
    "Boon of Fate": {"effects": {}, "deferred_features": []},
    "Boon of Irresistible Offense": {"effects": {}, "deferred_features": []},
    "Boon of Spell Recall": {"effects": {}, "deferred_features": []},
    "Boon of the Night Spirit": {"effects": {}, "deferred_features": []},
    "Boon of Truesight": {"effects": {}, "deferred_features": []},
    "Defense": {"effects": {}, "deferred_features": []},
    "Grappler": {"effects": {}, "deferred_features": []},
    "Great Weapon Fighting": {
        "effects": {"weapon_damage_die_minimum": 3},
        "deferred_features": [],
    },
    "Magic Initiate": {"effects": {}, "deferred_features": []},
    "Savage Attacker": {
        "effects": {"weapon_damage_reroll_once_per_turn": True},
        "deferred_features": [],
    },
    "Skilled": {"effects": {}, "deferred_features": []},
    "Two-Weapon Fighting": {"effects": {}, "deferred_features": []},
}

SKILL_GLITCH_FIXES = {
    "Na ture": "Nature",
    "Persua sion": "Persuasion",
    "Athlet ics": "Athletics",
    "Ath letics": "Athletics",
    "Investi gation": "Investigation",
    "In sight": "Insight",
}

EQUIPMENT_GLITCH_FIXES = {
    "En tertainer's Pack": "Entertainer's Pack",
    "Leather Ar mor": "Leather Armor",
    "ar mor": "armor",
    "Fo cus": "Focus",
    "Jav elins": "Javelins",
    "Ar rows": "Arrows",
    "Ar cane": "Arcane",
}
