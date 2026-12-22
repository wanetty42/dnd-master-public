import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api } from "./api";
import { CharacterOverview } from "./CharacterOverview";
import {
  ATTACK_FIELDS,
  INVENTORY_CATEGORIES,
  INVENTORY_FIELDS,
  MAX_SHEET_ROWS,
  SPELL_FIELDS,
  TABS,
  catalogSpellValues,
  errorMessage,
  makeRow,
  nullableText,
  numberValue,
  toAttackRows,
  toInventoryRows,
  toSpellRows,
} from "./characterSheetModel";
import type { DraftRow, Tab } from "./characterSheetModel";
import {
  CatalogPicker,
  DerivedAttackList,
  SheetListEditor,
} from "./CharacterSheetWidgets";
import type {
  CatalogItem,
  Character,
  CharacterAttackInput,
  CharacterSheetUpdatePayload,
  CharacterSpellInput,
  CharacterSummary,
  InventoryItemInput,
} from "./types";

export function CharacterSheetPage() {
  const { characterId = "" } = useParams();
  const navigate = useNavigate();

  const [characters, setCharacters] = useState<CharacterSummary[]>([]);
  const [character, setCharacter] = useState<Character | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [tab, setTab] = useState<Tab>("overview");

  const [inventoryDraft, setInventoryDraft] = useState<DraftRow[]>([]);
  const [spellDraft, setSpellDraft] = useState<DraftRow[]>([]);
  const [attackDraft, setAttackDraft] = useState<DraftRow[]>([]);

  const loadTokenRef = useRef(0);
  const activeCharacterIdRef = useRef(characterId);
  const spellDraftRef = useRef(spellDraft);
  useEffect(() => {
    spellDraftRef.current = spellDraft;
  }, [spellDraft]);

  const load = useCallback(async () => {
    if (!characterId) {
      return;
    }
    const token = ++loadTokenRef.current;
    setLoading(true);
    setError(null);
    try {
      const [nextCharacter, nextCharacters] = await Promise.all([
        api.character(characterId),
        api.characters(),
      ]);
      if (token !== loadTokenRef.current) {
        return;
      }
      setCharacter(nextCharacter);
      setCharacters(nextCharacters);
      setInventoryDraft(toInventoryRows(nextCharacter));
      setSpellDraft(toSpellRows(nextCharacter));
      setAttackDraft(toAttackRows(nextCharacter));
    } catch (loadError) {
      if (token !== loadTokenRef.current) {
        return;
      }
      setCharacter(null);
      setInventoryDraft([]);
      setSpellDraft([]);
      setAttackDraft([]);
      setError(errorMessage(loadError));
    } finally {
      if (token === loadTokenRef.current) {
        setLoading(false);
      }
    }
  }, [characterId]);

  useEffect(() => {
    activeCharacterIdRef.current = characterId;
  }, [characterId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function runUpdate(
    payload: CharacterSheetUpdatePayload,
  ): Promise<Character | null> {
    if (!character) {
      return null;
    }
    const requestCharacterId = character.id;
    setPending(true);
    setActionError(null);
    try {
      const updated = await api.updateCharacterSheet(
        requestCharacterId,
        payload,
      );
      if (updated.id !== activeCharacterIdRef.current) {
        return null;
      }
      setCharacter(updated);
      setCharacters((previous) =>
        previous.map((item) => (item.id === updated.id ? updated : item)),
      );
      return updated;
    } catch (updateFailure) {
      if (activeCharacterIdRef.current === requestCharacterId) {
        setActionError(errorMessage(updateFailure));
      }
      return null;
    } finally {
      setPending(false);
    }
  }

  async function saveInventory(rows: DraftRow[]) {
    const inventory: InventoryItemInput[] = rows
      .filter(
        (row) =>
          row.values.source !== "granted" &&
          (row.values.name ?? "").trim().length > 0,
      )
      .map((row) => ({
        name: (row.values.name ?? "").trim(),
        quantity: numberValue(row.values.quantity, 1),
        notes: nullableText(row.values.notes),
        catalog_item_id: row.values.catalog_item_id
          ? row.values.catalog_item_id
          : null,
      }));
    const updated = await runUpdate({ inventory });
    if (updated) {
      setInventoryDraft(toInventoryRows(updated));
    }
  }

  function addCatalogItem(item: CatalogItem) {
    const manualCount = inventoryDraft.filter(
      (row) => row.values.source !== "granted",
    ).length;
    if (manualCount >= MAX_SHEET_ROWS) {
      setActionError(
        `В инвентаре уже ${MAX_SHEET_ROWS} ручных строк — лимит листа исчерпан.`,
      );
      return;
    }
    setInventoryDraft((rows) => [
      ...rows,
      makeRow(INVENTORY_FIELDS, {
        name: item.name,
        quantity: "1",
        notes: "",
        catalog_item_id: item.id,
        source: "manual",
      }),
    ]);
    setActionError(null);
  }

  async function addCatalogSpell(item: CatalogItem) {
    const requestCharacterId = activeCharacterIdRef.current;
    const limitMessage = `В списке заклинаний уже ${MAX_SHEET_ROWS} строк — лимит листа исчерпан.`;
    if (spellDraftRef.current.length >= MAX_SHEET_ROWS) {
      setActionError(limitMessage);
      return;
    }
    let detailed: CatalogItem;
    try {
      detailed = await api.catalogItem(item.id);
    } catch {
      detailed = item;
    }
    if (activeCharacterIdRef.current !== requestCharacterId) {
      return;
    }
    if (spellDraftRef.current.length >= MAX_SHEET_ROWS) {
      setActionError(limitMessage);
      return;
    }
    const row = makeRow(SPELL_FIELDS, {
      name: detailed.name,
      level: String(detailed.level ?? 0),
      notes: "",
      catalog_item_id: detailed.id,
      ...catalogSpellValues(detailed),
    });
    setSpellDraft((rows) =>
      rows.length >= MAX_SHEET_ROWS ? rows : [...rows, row],
    );
    setActionError(null);
  }

  async function saveSpells(rows: DraftRow[]) {
    const spells: CharacterSpellInput[] = rows
      .filter((row) => (row.values.name ?? "").trim().length > 0)
      .map((row) => ({
        name: (row.values.name ?? "").trim(),
        level: numberValue(row.values.level),
        notes: nullableText(row.values.notes),
        catalog_item_id: row.values.catalog_item_id
          ? row.values.catalog_item_id
          : null,
      }));
    const updated = await runUpdate({ spells });
    if (updated) {
      setSpellDraft(toSpellRows(updated));
    }
  }

  async function saveAttacks(rows: DraftRow[]) {
    const attacks: CharacterAttackInput[] = rows
      .filter(
        (row) =>
          (row.values.name ?? "").trim().length > 0 &&
          (row.values.damage ?? "").trim().length > 0,
      )
      .map((row) => ({
        name: (row.values.name ?? "").trim(),
        attack_bonus: numberValue(row.values.attack_bonus),
        damage: (row.values.damage ?? "").trim(),
        notes: nullableText(row.values.notes),
      }));
    const updated = await runUpdate({ attacks });
    if (updated) {
      setAttackDraft(toAttackRows(updated));
    }
  }

  if (loading) {
    return <p className="muted">Открываем лист персонажа...</p>;
  }

  if (!character) {
    return (
      <div className="page">
        <p className="alert error">{error ?? "Персонаж не найден"}</p>
        <Link className="button ghost" to="/characters">
          Вернуться к персонажам
        </Link>
      </div>
    );
  }

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Лист персонажа</p>
          <h2>{character.name}</h2>
          <p className="muted">
            {character.species} · {character.character_class} ·{" "}
            {character.background} · уровень {character.level}
          </p>
        </div>
        <div className="sheet-actions">
          <select
            value={character.id}
            aria-label="Выбор персонажа"
            disabled={pending}
            onChange={(event) => navigate(`/characters/${event.target.value}`)}
          >
            {characters.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
          <Link className="button ghost" to="/characters">
            К персонажам
          </Link>
        </div>
      </header>

      {error && <p className="alert error">{error}</p>}
      {actionError && <p className="alert error">{actionError}</p>}

      <div className="tabs sheet-tabs" role="tablist">
        {TABS.map((item) => (
          <button
            key={item.key}
            className={tab === item.key ? "tab active" : "tab"}
            type="button"
            role="tab"
            aria-selected={tab === item.key}
            onClick={() => {
              setTab(item.key);
              setActionError(null);
            }}
          >
            {item.label}
          </button>
        ))}
      </div>

      {tab === "overview" && (
        <section className="card">
          <CharacterOverview
            character={character}
            extra={
              <label className="check inspiration-check">
                <input
                  type="checkbox"
                  checked={character.inspiration}
                  disabled={pending}
                  onChange={(event) =>
                    void runUpdate({ inspiration: event.target.checked })
                  }
                />
                Вдохновение
                <small className="muted">
                  Флаг награды; тратится вручную
                </small>
              </label>
            }
          />
          <p className="muted small">
            Хиты, кости хитов, ячейки заклинаний и спасброски от смерти
            отслеживает сервер: они меняются через ходы в кампании (атаки,
            заклинания, отдых), а не кнопками листа.
          </p>
        </section>
      )}

      {tab === "inventory" && (
        <SheetListEditor
          title="Инвентарь"
          hint="Строки «выдано сервером» принадлежат серверу: их нельзя менять или удалять. Сохраняются только ручные строки."
          fields={INVENTORY_FIELDS}
          rows={inventoryDraft}
          onRowsChange={setInventoryDraft}
          onSave={saveInventory}
          pending={pending}
          saveLabel="Сохранить инвентарь"
          extra={
            <CatalogPicker
              categories={INVENTORY_CATEGORIES}
              disabled={pending}
              onAdd={addCatalogItem}
            />
          }
        />
      )}

      {tab === "spells" && (
        <SheetListEditor
          title="Заклинания"
          hint="Уровень 0 — заговор. Время, дистанция, компоненты, длительность и описание берутся из каталога SRD; текст заметок не является расчётом механики."
          fields={SPELL_FIELDS}
          rows={spellDraft}
          onRowsChange={setSpellDraft}
          onSave={saveSpells}
          pending={pending}
          saveLabel="Сохранить заклинания"
          extra={
            <CatalogPicker
              categories={["spell"]}
              disabled={pending}
              onAdd={addCatalogSpell}
            />
          }
        />
      )}

      {tab === "attacks" && (
        <SheetListEditor
          title="Атаки"
          hint="Бонус и урон хранятся как текст и используются сервером при атаках в кампании (например «атакую кинжалом»)."
          fields={ATTACK_FIELDS}
          rows={attackDraft}
          onRowsChange={setAttackDraft}
          onSave={saveAttacks}
          pending={pending}
          saveLabel="Сохранить атаки"
          extra={<DerivedAttackList attacks={character.derived_attacks ?? []} />}
        />
      )}
    </div>
  );
}
