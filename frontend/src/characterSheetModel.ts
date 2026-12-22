import { ApiError } from "./api";
import type { CatalogCategory, CatalogItem, Character } from "./types";

export function errorMessage(error: unknown): string {
  return error instanceof ApiError
    ? error.message
    : "Не удалось выполнить запрос";
}

export type Tab = "overview" | "inventory" | "spells" | "attacks";

export const TABS: { key: Tab; label: string }[] = [
  { key: "overview", label: "Обзор" },
  { key: "inventory", label: "Инвентарь" },
  { key: "spells", label: "Заклинания" },
  { key: "attacks", label: "Атаки" },
];

export interface ListField {
  key: string;
  label: string;
  type: "text" | "number" | "readonly";
  min?: number;
  max?: number;
  maxLength?: number;
  wide?: boolean;
}

export interface DraftRow {
  uid: string;
  values: Record<string, string>;
}

export const MAX_SHEET_ROWS = 100;
export const NAME_MAX_LENGTH = 120;
export const NOTES_MAX_LENGTH = 1000;
export const DAMAGE_MAX_LENGTH = 100;

export const CATEGORY_LABELS: Record<CatalogCategory, string> = {
  weapon: "Оружие",
  armor: "Доспехи",
  gear: "Снаряжение",
  spell: "Заклинания",
};

export const INVENTORY_CATEGORIES: CatalogCategory[] = ["weapon", "armor", "gear"];

export const INVENTORY_FIELDS: ListField[] = [
  {
    key: "name",
    label: "Предмет",
    type: "text",
    maxLength: NAME_MAX_LENGTH,
  },
  { key: "quantity", label: "Кол-во", type: "number", min: 0, max: 9999 },
  {
    key: "notes",
    label: "Заметки",
    type: "text",
    maxLength: NOTES_MAX_LENGTH,
  },
];

export const SPELL_FIELDS: ListField[] = [
  {
    key: "name",
    label: "Заклинание",
    type: "text",
    maxLength: NAME_MAX_LENGTH,
  },
  { key: "level", label: "Уровень", type: "number", min: 0, max: 9 },
  { key: "casting_time", label: "Время сотворения", type: "readonly" },
  { key: "range", label: "Дистанция", type: "readonly" },
  { key: "components", label: "Компоненты", type: "readonly" },
  { key: "duration", label: "Длительность", type: "readonly" },
  { key: "concentration", label: "Концентрация", type: "readonly" },
  {
    key: "description",
    label: "Описание",
    type: "readonly",
    wide: true,
  },
  {
    key: "notes",
    label: "Заметки",
    type: "text",
    maxLength: NOTES_MAX_LENGTH,
  },
];

export const ATTACK_FIELDS: ListField[] = [
  {
    key: "name",
    label: "Атака",
    type: "text",
    maxLength: NAME_MAX_LENGTH,
  },
  { key: "attack_bonus", label: "Бонус", type: "number", min: -10, max: 30 },
  {
    key: "damage",
    label: "Урон",
    type: "text",
    maxLength: DAMAGE_MAX_LENGTH,
  },
  {
    key: "notes",
    label: "Заметки",
    type: "text",
    maxLength: NOTES_MAX_LENGTH,
  },
];

export function nullableText(value: string | undefined): string | null {
  const trimmed = (value ?? "").trim();
  return trimmed === "" ? null : trimmed;
}

export function numberValue(value: string | undefined, fallback = 0): number {
  const trimmed = (value ?? "").trim();
  if (trimmed === "") {
    return fallback;
  }
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : fallback;
}

export function makeRow(fields: ListField[], values: Record<string, string> = {}) {
  const initial: Record<string, string> = { ...values };
  for (const field of fields) {
    if (initial[field.key] === undefined) {
      initial[field.key] = "";
    }
  }
  return { uid: crypto.randomUUID(), values: initial };
}

export function toInventoryRows(character: Character): DraftRow[] {
  return character.inventory.map((item) =>
    makeRow(INVENTORY_FIELDS, {
      name: item.name,
      quantity: String(item.quantity),
      notes: item.notes ?? "",
      catalog_item_id: item.catalog_item_id ?? "",
      source: item.source,
    }),
  );
}

export function catalogSpellValues(item: CatalogItem | null): Record<string, string> {
  const properties = item?.properties;
  let concentration = "";
  if (item !== null) {
    concentration = properties?.concentration ? "Да" : "Нет";
  }
  return {
    casting_time: properties?.casting_time ?? "",
    range: properties?.range ?? "",
    components: properties?.components ?? "",
    duration: properties?.duration ?? "",
    concentration,
    description: properties?.description ?? "",
  };
}

export function toSpellRows(character: Character): DraftRow[] {
  return character.spells.map((spell) =>
    makeRow(SPELL_FIELDS, {
      name: spell.name,
      level: String(spell.level),
      notes: spell.notes ?? "",
      catalog_item_id: spell.catalog_item_id ?? "",
      ...catalogSpellValues(spell.catalog),
    }),
  );
}

export function toAttackRows(character: Character): DraftRow[] {
  return character.attacks.map((attack) =>
    makeRow(ATTACK_FIELDS, {
      name: attack.name,
      attack_bonus: String(attack.attack_bonus),
      damage: attack.damage,
      notes: attack.notes ?? "",
    }),
  );
}

export function catalogCategoryLabel(category: CatalogCategory): string {
  return CATEGORY_LABELS[category];
}

export function catalogItemDetails(item: CatalogItem): string[] {
  const properties = item.properties;
  if (item.category === "spell") {
    const level =
      item.level === 0 ? "заговор" : `уровень ${item.level ?? "?"}`;
    return [
      level,
      item.school,
      properties.casting_time,
      properties.concentration ? "концентрация" : null,
    ].filter((value): value is string => Boolean(value));
  }
  return [properties.damage, properties.cost].filter(
    (value): value is string => Boolean(value),
  );
}
