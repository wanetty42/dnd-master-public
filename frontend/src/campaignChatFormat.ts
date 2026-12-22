import { ApiError } from "./api";
import type {
  Campaign,
  CampaignMessage,
  CampaignSummary,
  CharacterSummary,
  CombatEvent,
  CombatPayload,
  Roll,
} from "./types";

export function errorMessage(error: unknown): string {
  return error instanceof ApiError
    ? error.message
    : "Не удалось выполнить запрос";
}

function signed(value: number): string {
  return value >= 0 ? `+${value}` : `${value}`;
}

export const LOG_EXPORT_LIMIT = 500;

const DIFFICULTY_LABELS: Record<string, string> = {
  very_easy: "очень лёгкая",
  easy: "лёгкая",
  medium: "средняя",
  hard: "сложная",
  very_hard: "очень сложная",
};

const MODE_LABELS: Record<string, string> = {
  advantage: "преимущество",
  disadvantage: "помеха",
};

export function rollTitle(roll: Roll): string {
  if (roll.label) {
    return roll.label;
  }
  return `${roll.ability_label}${roll.skill ? ` · ${roll.skill}` : ""}`;
}

export function rollDiceText(roll: Roll): string {
  const modeLabel =
    roll.mode && roll.mode !== "normal" ? MODE_LABELS[roll.mode] : undefined;
  const diceText =
    roll.dice && roll.dice.length > 1
      ? `2d20 [${roll.dice.join(", ")}] → ${roll.d20}`
      : `d20 ${roll.d20}`;
  const difficultyLabel = roll.difficulty
    ? DIFFICULTY_LABELS[roll.difficulty]
    : undefined;
  const dcText = difficultyLabel
    ? `DC ${roll.dc} (${difficultyLabel})`
    : `DC ${roll.dc}`;
  const modeText = modeLabel ? ` · ${modeLabel}` : "";
  const penaltyText = roll.exhaustion_penalty
    ? ` · штраф истощения ${roll.exhaustion_penalty}`
    : "";
  return `${diceText} ${signed(roll.modifier)} = ${roll.total} против ${dcText}${modeText}${penaltyText}`;
}

export function rollOutcomeText(roll: Roll): string {
  const contestText = roll.contest ? " · контест" : "";
  const autoFailText = roll.auto_fail ? " · авто-провал" : "";
  return `${roll.success ? "Успех" : "Провал"}${roll.proficient ? " · владение" : ""}${contestText}${autoFailText}`;
}

export function rollContestText(roll: Roll): string | null {
  const contest = roll.contest;
  if (!contest) {
    return null;
  }
  const active = contest.resolution === "contest:active";
  const resolution = active ? "активный" : "пассивный";
  if (contest.opponent_d20 !== null) {
    const modifier =
      contest.opponent_modifier !== null ? signed(contest.opponent_modifier) : "";
    return `Контест (${contest.opponent}, ${resolution}): d20 ${contest.opponent_d20} ${modifier} = ${contest.opponent_total}; цель ${contest.target}`;
  }
  return `Контест (${contest.opponent}, ${resolution}): значение ${contest.opponent_total}; цель ${contest.target}`;
}

const DAMAGE_TYPE_LABELS: Record<string, string> = {
  Acid: "кислотный",
  Bludgeoning: "дробящий",
  Cold: "холод",
  Fire: "огонь",
  Force: "силовой",
  Lightning: "молния",
  Necrotic: "некротический",
  Piercing: "колющий",
  Poison: "яд",
  Psychic: "психический",
  Radiant: "сияющий",
  Slashing: "режущий",
  Thunder: "гром",
};

const DEATH_SAVE_OUTCOME_LABELS: Record<string, string> = {
  success: "успех",
  failure: "провал",
  stabilized: "персонаж стабилен",
  dead: "персонаж погиб",
  critical_success: "критический успех: 1 хит",
  critical_failure: "критический провал: смерть",
};

const FEAT_LABELS: Record<string, string> = {
  Alert: "Бдительность",
  Archery: "Стрельба из лука",
  "Great Weapon Fighting": "Бой с большим оружием",
  "Savage Attacker": "Беспощадный атакующий",
};

const FEATURE_LABELS: Record<string, string> = {
  "Sneak Attack": "Скрытая атака",
};

function damageRollText(roll: CombatEvent["damage"]): string {
  return (roll ?? [])
    .map((entry) => {
      const parts = [`${entry.amount}`];
      if (entry.dice) {
        parts.push(`(${entry.dice})`);
      }
      if (entry.type) {
        parts.push(DAMAGE_TYPE_LABELS[entry.type] ?? entry.type);
      }
      if (entry.critical) {
        parts.push("крит.");
      }
      if (entry.applied_feats && entry.applied_feats.length > 0) {
        parts.push(
          `черты: ${entry.applied_feats
            .map((feat) => FEAT_LABELS[feat] ?? feat)
            .join(", ")}`,
        );
      }
      if (
        entry.alternate_amount !== null &&
        entry.alternate_amount !== undefined
      ) {
        parts.push(`выбран ${entry.amount}, отброшен ${entry.alternate_amount}`);
      }
      if (entry.feature) {
        parts.push(
          `особенность: ${FEATURE_LABELS[entry.feature] ?? entry.feature}`,
        );
      }
      return parts.join(" ");
    })
    .join(" + ");
}

function slotLevelText(slotLevel: number | undefined): string {
  return slotLevel !== undefined ? `, ячейкой ${slotLevel} уровня` : "";
}

function slotsRestoredText(
  slots: Record<string, number> | undefined,
): string {
  if (!slots) {
    return "";
  }
  if ("pact" in slots) {
    return ` Восстановлены ячейки магии договора: ${slots.pact}`;
  }
  const perLevel = Object.entries(slots)
    .map(([level, count]) => `уровень ${level} — ${count}`)
    .join(", ");
  return ` Восстановлены ячейки заклинаний: ${perLevel}`;
}

const RESOURCE_LABELS: Record<string, string> = {
  rages: "ярость",
  bardic_inspiration: "вдохновение барда",
  channel_divinity: "божественный канал",
  second_wind: "второе дыхание",
  focus_points: "очки фокуса",
  lay_on_hands: "наложение рук",
  sorcery_points: "очки чародейства",
  magical_cunning: "магическая хитрость",
};

const ABILITY_LABELS: Record<string, string> = {
  rage: "ярость",
  rage_end: "завершение ярости",
  dodge: "уклонение",
  second_wind: "второе дыхание",
  lay_on_hands: "наложение рук",
  divine_spark: "божественная искра",
  turn_undead: "изгнание нежити",
  flurry: "шквал ударов",
  step_of_the_wind: "шаг ветра",
  bardic_inspiration: "бардовское вдохновение",
  stunning_strike: "оглушающий удар",
  magical_cunning: "магическая хитрость",
  sorcery_conversion: "конвертация чародейства",
  resourceful: "находчивость",
};

function resourceLabel(resource: string | undefined): string {
  return RESOURCE_LABELS[resource ?? ""] ?? resource ?? "ресурс";
}

function resourcesRestoredText(
  restored: Record<string, number> | undefined,
): string {
  if (!restored || Object.keys(restored).length === 0) {
    return "";
  }
  const perResource = Object.entries(restored)
    .map(([resource, count]) => `${resourceLabel(resource)} — ${count}`)
    .join(", ");
  return `; классовые ресурсы: ${perResource}`;
}

function combatEventLines(event: CombatEvent): string[] {
  switch (event.type) {
    case "attack":
    case "monster_attack": {
      const label =
        (event.action ?? "атака") + slotLevelText(event.slot_level);
      const hit = event.hit ? "попадание" : "промах";
      const crit = event.critical ? " (критический бросок)" : "";
      const ac =
        event.target_ac !== null && event.target_ac !== undefined
          ? ` против AC ${event.target_ac}`
          : "";
      const penalty = event.exhaustion_penalty
        ? ` (штраф истощения ${event.exhaustion_penalty})`
        : "";
      const damage = damageRollText(event.damage);
      return [
        `${label}: ${event.attacker} → ${event.target}: d20 ${event.d20} ${signed(event.attack_bonus ?? 0)} = ${event.attack_total}${penalty}${ac} — ${hit}${crit}` +
          (damage ? `; урон ${damage}` : ""),
      ];
    }
    case "save": {
      const outcome = event.success ? "успех" : "провал";
      const damage = damageRollText(event.damage);
      const half =
        event.save_effect === "half" && event.success
          ? " (половина урона)"
          : "";
      const actionLabel = event.action ? ` от «${event.action}»` : "";
      return [
        `Спасбросок${actionLabel} ${event.actor} (${event.ability}${slotLevelText(event.slot_level)}): d20 ${event.d20} ${signed(event.modifier ?? 0)} = ${event.total} против DC ${event.dc} — ${outcome}` +
          (damage ? `; урон ${damage}` : "") +
          half,
      ];
    }
    case "damage": {
      const typeLabel = event.damage_type
        ? ` (${DAMAGE_TYPE_LABELS[event.damage_type] ?? event.damage_type})`
        : "";
      const status = event.dead
        ? " — цель повержена"
        : event.knocked_out
          ? " — цель без сознания"
          : "";
      const tempText =
        event.temp_hp_before !== undefined &&
        event.temp_hp_after !== undefined &&
        event.temp_hp_before !== event.temp_hp_after
          ? ` (временные хиты ${event.temp_hp_before} → ${event.temp_hp_after})`
          : "";
      return [
        `Урон ${event.amount}${typeLabel}: хиты ${event.hp_before} → ${event.hp_after}${tempText}${status}`,
      ];
    }
    case "heal":
      return [
        `Лечение ${event.amount}: хиты ${event.hp_before} → ${event.hp_after}`,
      ];
    case "temp_hp":
      return [
        `Временные хиты: ${event.temp_hp_before} → ${event.temp_hp_after}`,
      ];
    case "death_save": {
      const outcome =
        DEATH_SAVE_OUTCOME_LABELS[event.outcome ?? ""] ?? event.outcome;
      return [
        `Спасбросок от смерти: d20 ${event.d20} — ${outcome} (успехи ${event.successes}/3, провалы ${event.failures}/3)`,
      ];
    }
    case "death_save_failure": {
      const source = event.source ?? "неизвестный источник";
      if (!event.failures_added) {
        if (source.includes("истощение")) {
          return [`Смерть от истощения (${source})`];
        }
        return [`Массивный урон: мгновенная смерть (${source})`];
      }
      const outcome = event.dead
        ? "персонаж погиб"
        : `провалы ${event.failures}/3`;
      return [
        `Провал спасброска от смерти без броска: +${event.failures_added} (${source}) — ${outcome}`,
      ];
    }
    case "condition": {
      if (event.reason === "removed") {
        return [
          `Состояние «${event.condition}» снято с ${event.target} (источник: ${event.source})`,
        ];
      }
      if (event.reason === "reduced") {
        return [
          `Состояние «${event.condition}» у ${event.target} уменьшено до уровня ${event.level} (источник: ${event.source})`,
        ];
      }
      return [
        `Состояние «${event.condition}» на ${event.target} (источник: ${event.source})`,
      ];
    }
    case "concentration_save":
      return [
        `Спасбросок концентрации: d20 ${event.d20} ${signed(event.modifier ?? 0)} = ${event.total} против DC ${event.dc} — ${event.success ? "удержана" : "прервана"}`,
      ];
    case "concentration_break":
      return [`Концентрация на «${event.spell}» прервана`];
    case "short_rest":
      return [
        `Короткий отдых: хиты ${event.hp_before} → ${event.hp_after}, костей хитов потрачено ${event.hit_dice_spent}, осталось ${event.hit_dice_remaining}` +
          slotsRestoredText(event.slots_restored) +
          resourcesRestoredText(event.resources_restored),
      ];
    case "long_rest": {
      const restored: string[] = [];
      if (event.hit_dice_restored) {
        restored.push(`восстановлено костей хитов ${event.hit_dice_restored}`);
      }
      const slots = slotsRestoredText(event.slots_restored).trim();
      if (slots) {
        restored.push(slots);
      }
      if (event.death_saves_reset) {
        restored.push("спасброски от смерти сброшены");
      }
      const resources = resourcesRestoredText(event.resources_restored).trim();
      if (resources) {
        restored.push(resources);
      }
      return [
        `Долгий отдых: хиты ${event.hp_before} → ${event.hp_after}, кости хитов восстановлены, временные хиты сняты (${event.temp_hp_removed})` +
          (restored.length ? `; ${restored.join(", ")}` : ""),
      ];
    }
    case "resource": {
      const label = resourceLabel(event.resource);
      const parts: string[] = [];
      if (event.spent) {
        parts.push(`потрачено ${event.spent}`);
      }
      if (event.restored) {
        parts.push(`восстановлено ${event.restored}`);
      }
      const change = parts.length ? `: ${parts.join(", ")}` : "";
      return [
        `${label} (${event.actor})${change} — осталось ${event.remaining} из ${event.total}`,
      ];
    }
    case "ability": {
      const label = ABILITY_LABELS[event.ability ?? ""] ?? event.ability ?? "способность";
      const target = event.target ? ` → ${event.target}` : "";
      const detail = event.detail ? `: ${event.detail}` : "";
      return [`${label} (${event.actor})${target}${detail}`];
    }
    case "rage": {
      if (event.state === "start") {
        return [
          `Ярость (${event.actor}): началась — бонус урона ${event.damage_bonus}, осталось раундов ${event.rounds_left}`,
        ];
      }
      const reason = event.reason ? ` (${event.reason})` : "";
      return [`Ярость (${event.actor}): закончилась${reason}`];
    }
    default:
      return [];
  }
}

export function combatCardLines(combat: CombatPayload): string[] {
  const lines: string[] = [];
  if (combat.note) {
    lines.push(`Примечание: ${combat.note}`);
  }
  for (const entry of combat.initiative) {
    lines.push(
      `Инициатива ${entry.combatant}: d20 ${entry.d20} ${signed(entry.bonus)} = ${entry.total}`,
    );
  }
  for (const event of combat.events) {
    lines.push(...combatEventLines(event));
  }
  return lines;
}

export function mergeMessages(
  current: CampaignMessage[],
  incoming: CampaignMessage[],
): CampaignMessage[] {
  const byId = new Map(current.map((message) => [message.id, message]));
  for (const message of incoming) {
    byId.set(message.id, message);
  }
  return [...byId.values()].sort((left, right) => left.sequence - right.sequence);
}

export function summaryIsEmpty(summary: CampaignSummary): boolean {
  return (
    summary.facts.length === 0 &&
    summary.goals.length === 0 &&
    summary.npcs.length === 0 &&
    summary.locations.length === 0 &&
    summary.open_threads.length === 0
  );
}

export function logFileName(name: string): string {
  const safe = Array.from(name.trim())
    .map((char) =>
      /[<>:"/\\|?*]/.test(char) || char.charCodeAt(0) < 32 ? "-" : char,
    )
    .join("")
    .replace(/\s+/g, "_")
    .slice(0, 80);
  return `${safe || "campaign"}-log.txt`;
}

export function buildLogText(
  campaign: Campaign,
  character: CharacterSummary | null,
  messages: CampaignMessage[],
  notice: string | null = null,
): string {
  const header = [
    campaign.name,
    character
      ? `${character.name} · ${character.species} · ${character.character_class} · уровень ${character.level}`
      : null,
    `Выгрузка: ${new Date().toLocaleString("ru-RU")}`,
    notice,
  ]
    .filter((line): line is string => Boolean(line))
    .join("\n");

  const blocks = messages.map((message) => {
    const lines = [
      message.role === "user" ? "Вы" : "Мастер",
      "",
      message.content.trim(),
    ];
    if (message.roll) {
      lines.push(
        "",
        rollTitle(message.roll),
        rollDiceText(message.roll),
        rollOutcomeText(message.roll),
      );
      const contestText = rollContestText(message.roll);
      if (contestText) {
        lines.push(contestText);
      }
    }
    if (message.combat) {
      lines.push(
        "",
        `Бой (рассчитано сервером)${
          message.combat.round !== undefined
            ? ` · раунд ${message.combat.round}`
            : ""
        }`,
      );
      lines.push(...combatCardLines(message.combat));
      if (message.combat.combat_over) {
        lines.push("Бой завершён");
      }
    }
    if (message.sources.length > 0) {
      lines.push("", `Источники SRD (${message.sources.length})`);
      for (const source of message.sources) {
        lines.push(
          "",
          source.title,
          `${source.section} · ${source.source} · ${source.license}`,
          source.excerpt,
        );
      }
    }
    return lines.join("\n");
  });

  return [header, ...blocks].join("\n\n---\n\n");
}
