import type {
  AbilityKey,
  AbilityScoreMethod,
  AsiAllocation,
  BackgroundBonusMode,
  CharacterOptions,
  CharacterSummary,
  FeatOption,
  SpeciesOption,
} from "./types";

export const ABILITIES: AbilityKey[] = [
  "strength",
  "dexterity",
  "constitution",
  "intelligence",
  "wisdom",
  "charisma",
];

export const ASI_FEAT_KEY = "Ability Score Improvement";

export const FEAT_MECHANICS_LABELS: Record<FeatOption["mechanics_status"], string> = {
  supported: "механика поддержана",
  partial: "механика поддержана частично",
  deferred: "механика отложена",
};

export const FALLBACK_STANDARD_ARRAY = [15, 14, 13, 12, 10, 8];

export type Stats = Record<AbilityKey, number>;

export const DEFAULT_STATS: Stats = {
  strength: 8,
  dexterity: 8,
  constitution: 8,
  intelligence: 8,
  wisdom: 8,
  charisma: 8,
};

export interface BackgroundBonusSelection {
  mode: BackgroundBonusMode;
  plus_two: AbilityKey | null;
  plus_one: AbilityKey | null;
}

export interface CharacterDraft {
  name: string;
  level: number;
  species: string;
  character_class: string;
  background: string;
  ability_score_method: AbilityScoreMethod | null;
  background_bonus: BackgroundBonusSelection;
  stats: Stats;
  notes: string;
  skills: string[];
  subspecies: string;
  subclass: string;
  feats: string[];
  asi_allocations: AsiAllocation[];
  languages: string[];
}

export function abilityBonusesFromAllocations(
  allocations: AsiAllocation[],
): Partial<Record<AbilityKey, number>> {
  const bonuses: Partial<Record<AbilityKey, number>> = {};
  for (const ability of ABILITIES) {
    bonuses[ability] = 0;
  }
  for (const allocation of allocations) {
    if (allocation.mode === "single") {
      bonuses[allocation.ability] = (bonuses[allocation.ability] ?? 0) + 2;
    } else {
      for (const ability of allocation.abilities) {
        bonuses[ability] = (bonuses[ability] ?? 0) + 1;
      }
    }
  }
  return bonuses;
}

export function cloneAllocations(allocations: AsiAllocation[]): AsiAllocation[] {
  return allocations.map((allocation) =>
    allocation.mode === "single"
      ? { mode: "single", ability: allocation.ability }
      : {
          mode: "split",
          abilities: [
            allocation.abilities[0],
            allocation.abilities[1],
          ] as [AbilityKey, AbilityKey],
        },
  );
}

export function storedFeatBonuses(
  character: CharacterSummary,
): Partial<Record<AbilityKey, number>> {
  const stored = character.data.feat_ability_bonuses;
  if (stored && typeof stored === "object") {
    return stored;
  }
  return abilityBonusesFromAllocations(
    character.data.rule_options?.asi_allocations ?? [],
  );
}

export function bonusSelectionFromCharacter(
  character: CharacterSummary,
): BackgroundBonusSelection {
  const allocation = character.data.background_ability_bonus ?? {};
  const positive = ABILITIES.filter((ability) => (allocation[ability] ?? 0) > 0);
  if (
    positive.length === 3 &&
    positive.every((ability) => allocation[ability] === 1)
  ) {
    return { mode: "one_one_one", plus_two: null, plus_one: null };
  }
  const plusTwo = positive.find((ability) => allocation[ability] === 2);
  const plusOne = positive.find((ability) => allocation[ability] === 1);
  if (plusTwo && plusOne) {
    return { mode: "two_one", plus_two: plusTwo, plus_one: plusOne };
  }
  return { mode: "two_one", plus_two: null, plus_one: null };
}

export function draftFromCharacter(character: CharacterSummary): CharacterDraft {
  const legacySkills = Array.isArray(character.data.skills)
    ? (character.data.skills as string[])
    : [];
  const bonus = character.data.background_ability_bonus ?? {};
  const featBonus = storedFeatBonuses(character);
  return {
    name: character.name,
    level: character.level,
    species: character.species,
    character_class: character.character_class,
    background: character.background,
    ability_score_method: character.data.ability_score_method ?? "manual",
    background_bonus: bonusSelectionFromCharacter(character),
    stats: {
      strength:
        character.strength -
        (bonus.strength ?? 0) -
        (featBonus.strength ?? 0),
      dexterity:
        character.dexterity -
        (bonus.dexterity ?? 0) -
        (featBonus.dexterity ?? 0),
      constitution:
        character.constitution -
        (bonus.constitution ?? 0) -
        (featBonus.constitution ?? 0),
      intelligence:
        character.intelligence -
        (bonus.intelligence ?? 0) -
        (featBonus.intelligence ?? 0),
      wisdom:
        character.wisdom -
        (bonus.wisdom ?? 0) -
        (featBonus.wisdom ?? 0),
      charisma:
        character.charisma -
        (bonus.charisma ?? 0) -
        (featBonus.charisma ?? 0),
    },
    notes: character.notes ?? "",
    skills: [...(character.data.skill_proficiencies ?? legacySkills)],
    subspecies: character.data.rule_options?.subspecies ?? "",
    subclass: character.data.rule_options?.subclass ?? "",
    feats: [...(character.data.rule_options?.feats ?? [])],
    asi_allocations: cloneAllocations(
      character.data.rule_options?.asi_allocations ?? [],
    ),
    languages: [...(character.data.rule_options?.languages ?? [])],
  };
}

export function emptyDraft(options: CharacterOptions): CharacterDraft {
  const background = options.backgrounds[0];
  return {
    name: "",
    level: options.level.min,
    species: options.species[0]?.name ?? "",
    character_class: options.classes[0]?.name ?? "",
    background: background?.name ?? "",
    ability_score_method: null,
    background_bonus: { mode: "two_one", plus_two: null, plus_one: null },
    stats: { ...DEFAULT_STATS },
    notes: "",
    skills: background ? [...background.skills] : [],
    subspecies: "",
    subclass: "",
    feats: [],
    asi_allocations: [],
    languages: [...options.language_rules.fixed],
  };
}

export function standardArrayValues(options: CharacterOptions): number[] {
  const method = options.ability_generation.methods.find(
    (item) => item.key === "standard_array",
  );
  return [...(method?.values ?? FALLBACK_STANDARD_ARRAY)].sort(
    (left, right) => right - left,
  );
}

export function picksFromStats(
  stats: Stats,
  values: number[],
): Partial<Record<AbilityKey, number>> {
  const remaining = [...values];
  const picks: Partial<Record<AbilityKey, number>> = {};
  for (const ability of ABILITIES) {
    const index = remaining.indexOf(stats[ability]);
    if (index !== -1) {
      picks[ability] = stats[ability];
      remaining.splice(index, 1);
    }
  }
  return picks;
}

export function standardPickedStats(
  picks: Partial<Record<AbilityKey, number>>,
): Stats {
  const stats = { ...DEFAULT_STATS };
  for (const ability of ABILITIES) {
    stats[ability] = picks[ability] ?? stats[ability];
  }
  return stats;
}

export function clampStats(stats: Stats, min: number, max: number): Stats {
  const next = { ...stats };
  for (const ability of ABILITIES) {
    const score = Number.isFinite(next[ability]) ? next[ability] : min;
    next[ability] = Math.min(max, Math.max(min, Math.round(score)));
  }
  return next;
}

export function sortedKey(values: number[]): string {
  return [...values].sort((left, right) => left - right).join(",");
}

export function speciesOptionLabel(item: SpeciesOption): string {
  const darkvision = item.darkvision
    ? `, тёмное зрение ${item.darkvision} фт`
    : "";
  return `${item.name} (скорость ${item.speed} фт${darkvision})`;
}

export interface FeatSelectionContext {
  level: number;
  bonusOriginFeat: boolean;
  backgroundOriginFeat: string | null;
  fightingStyleLevel: number | null;
}

export function featSelectionContext(
  options: CharacterOptions,
  level: number,
  species: string,
  characterClass: string,
  background: string,
): FeatSelectionContext {
  const speciesOption = options.species.find((item) => item.name === species);
  const backgroundOption = options.backgrounds.find(
    (item) => item.name === background,
  );
  const classOption = options.classes.find(
    (item) => item.name === characterClass,
  );
  return {
    level,
    bonusOriginFeat: Boolean(speciesOption?.bonus_origin_feat),
    backgroundOriginFeat: backgroundOption?.origin_feat ?? null,
    fightingStyleLevel: classOption?.fighting_style_level ?? null,
  };
}

export function isFeatSelectable(
  feat: FeatOption,
  context: FeatSelectionContext,
): boolean {
  if (feat.level_requirement > context.level) {
    return false;
  }
  if (feat.category === "Origin") {
    if (!context.bonusOriginFeat) {
      return false;
    }
    if (
      context.backgroundOriginFeat === feat.key &&
      !feat.repeatable
    ) {
      return false;
    }
    return true;
  }
  if (feat.category === "Fighting Style") {
    return (
      context.fightingStyleLevel !== null &&
      context.level >= context.fightingStyleLevel
    );
  }
  return true;
}

export function fixedLanguagesFor(
  options: CharacterOptions,
  characterClass: string,
  level: number,
): string[] {
  const fixed = new Set(options.language_rules.fixed);
  const classOption = options.classes.find(
    (item) => item.name === characterClass,
  );
  for (const grant of classOption?.fixed_languages ?? []) {
    if (grant.level <= level) {
      fixed.add(grant.language);
    }
  }
  return [...fixed];
}

export function extraLanguageChoicesFor(
  options: CharacterOptions,
  characterClass: string,
  level: number,
): number {
  const classOption = options.classes.find(
    (item) => item.name === characterClass,
  );
  return (classOption?.extra_language_choices ?? [])
    .filter((grant) => grant.level <= level)
    .reduce((total, grant) => total + grant.count, 0);
}

export function reconcileLanguages(
  previous: string[],
  options: CharacterOptions,
  characterClass: string,
  level: number,
): string[] {
  const fixed = fixedLanguagesFor(options, characterClass, level);
  const extraChoices = extraLanguageChoicesFor(options, characterClass, level);
  const standard = new Set(options.language_rules.standard);
  const rare = new Set(options.language_rules.rare);
  const maxChoices = options.language_rules.standard_choices + extraChoices;
  const result: string[] = [];
  let rareCount = 0;
  for (const language of previous) {
    if (fixed.includes(language) || result.includes(language)) {
      continue;
    }
    if (result.length >= maxChoices) {
      continue;
    }
    if (standard.has(language)) {
      result.push(language);
    } else if (rare.has(language) && rareCount < extraChoices) {
      result.push(language);
      rareCount += 1;
    }
  }
  return [...fixed, ...result];
}
