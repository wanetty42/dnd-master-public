
from app.rules.intent import detect_turn_intent


def test_explicit_skill_check() -> None:
    intent = detect_turn_intent("Проверка скрытности.")
    assert intent.kind == "check"
    assert intent.ability == "dexterity"
    assert intent.skill == "Stealth"
    assert intent.check_key == "skill:Stealth"


def test_tool_check_from_text() -> None:
    intent = detect_turn_intent("Взламываю замок отмычками.")
    assert intent.kind == "check"
    assert intent.skill is None
    assert intent.tool == "Thieves' Tools"
    assert intent.ability == "dexterity"
    assert intent.category == "physical"


def test_hide_action_is_contest_stealth_check() -> None:
    intent = detect_turn_intent("Я прячусь за колонной.")
    assert intent.kind == "check"
    assert intent.skill == "Stealth"
    assert intent.ability == "dexterity"
    assert intent.check_key == "action:hide"
    assert intent.contest is True


def test_conflicting_explicit_checks_are_ambiguous() -> None:
    intent = detect_turn_intent("Бросаю проверку скрытности и убеждения.")
    assert intent.kind == "ambiguous"
    assert intent.ambiguous_reason is not None


def test_death_save_and_rest_classification() -> None:
    intent = detect_turn_intent("Делаю спасбросок от смерти.")
    assert intent.kind == "death_save"
    intent = detect_turn_intent("Я делаю спасброски от смерти, пытаясь выкарабкаться.")
    assert intent.kind == "death_save"
    intent = detect_turn_intent("Устраиваю короткий отдых.")
    assert intent.kind == "rest"
    assert intent.rest_kind == "short"
    intent = detect_turn_intent("Мы делаем долгий отдых в лагере.")
    assert intent.kind == "rest"
    assert intent.rest_kind == "long"
    intent = detect_turn_intent("Я отдыхаю.")
    assert intent.kind == "ambiguous"
    assert intent.ambiguous_reason is not None


def test_long_rest_does_not_declare_hit_dice() -> None:
    intent = detect_turn_intent("Долгий отдых, трачу 2 кости хитов.")
    assert intent.kind == "rest"
    assert intent.rest_kind == "long"
    assert intent.hit_dice_count is None


def test_lay_on_hands_declares_amount() -> None:
    intent = detect_turn_intent("Накладываю руки, трачу 5 хитов.")
    assert intent.kind == "ability"
    assert intent.ability_key == "lay_on_hands"
    assert intent.amount == 5

    worded = detect_turn_intent("Накладываю руки, пять хитов.")
    assert worded.amount == 5

    missing = detect_turn_intent("Использую наложение рук.")
    assert missing.kind == "ability"
    assert missing.ability_key == "lay_on_hands"
    assert missing.amount is None

    conflicting = detect_turn_intent("Накладываю руки: 2 хита и 3 хита.")
    assert conflicting.kind == "ambiguous"


def test_channel_divinity_and_divine_spark_ambiguity() -> None:
    generic = detect_turn_intent("Использую божественный канал.")
    assert generic.kind == "ambiguous"
    assert generic.ambiguous_reason is not None
    assert "изгнание нежити" in generic.ambiguous_reason

    unclear = detect_turn_intent("Божественная искра.")
    assert unclear.kind == "ambiguous"
    assert "лечит или наносит урон" in unclear.ambiguous_reason

    both = detect_turn_intent(
        "Божественной искрой лечу и наношу урон гоблину."
    )
    assert both.kind == "ambiguous"


def test_stunning_strike_flag_in_attack() -> None:
    intent = detect_turn_intent("Бью гоблина посохом с оглушающим ударом.")
    assert intent.kind == "attack"
    assert intent.stunning_strike is True

    plain = detect_turn_intent("Бью гоблина посохом.")
    assert plain.kind == "attack"
    assert plain.stunning_strike is False

    verbal = detect_turn_intent("Оглушаю гоблина.")
    assert verbal.kind == "attack"
    assert verbal.stunning_strike is True


def test_sorcery_conversion_modes_and_levels() -> None:
    create = detect_turn_intent("Создаю ячейку 1 уровня из очков.")
    assert create.kind == "ability"
    assert create.ability_key == "sorcery_conversion"
    assert create.ability_mode == "slot_from_points"
    assert create.amount == 1

    convert = detect_turn_intent("Трачу ячейку 2 уровня на очки.")
    assert convert.kind == "ability"
    assert convert.ability_key == "sorcery_conversion"
    assert convert.ability_mode == "points_from_slot"
    assert convert.amount == 2

    missing_level = detect_turn_intent("Конвертирую очки в ячейку.")
    assert missing_level.kind == "ambiguous"
    assert "уровень ячейки" in (missing_level.ambiguous_reason or "")

    too_high = detect_turn_intent("Трачу ячейку 6 уровня на очки.")
    assert too_high.kind == "ambiguous"
    assert "1–5" in (too_high.ambiguous_reason or "")


def test_conflicting_weapon_grip_is_ambiguous() -> None:
    intent = detect_turn_intent(
        "Атакую гоблина мечом одной рукой, а затем двумя руками."
    )
    assert intent.kind == "ambiguous"
    assert intent.category == "combat"
    assert intent.weapon_grip is None
    assert "хват" in (intent.ambiguous_reason or "")


