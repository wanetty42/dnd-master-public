import { useRef, useState } from "react";
import type { ReactNode } from "react";

import { api } from "./api";
import {
  CATEGORY_LABELS,
  MAX_SHEET_ROWS,
  catalogCategoryLabel,
  catalogItemDetails,
  errorMessage,
  makeRow,
} from "./characterSheetModel";
import type { DraftRow, ListField } from "./characterSheetModel";
import type {
  CatalogCategory,
  CatalogItem,
  DerivedAttack,
} from "./types";

export function SheetListEditor({
  title,
  hint,
  fields,
  rows,
  onRowsChange,
  onSave,
  pending,
  saveLabel,
  extra,
}: {
  title: string;
  hint: string;
  fields: ListField[];
  rows: DraftRow[];
  onRowsChange: (rows: DraftRow[]) => void;
  onSave: (rows: DraftRow[]) => Promise<void>;
  pending: boolean;
  saveLabel: string;
  extra?: ReactNode;
}) {
  function updateCell(index: number, key: string, value: string) {
    onRowsChange(
      rows.map((row, rowIndex) =>
        rowIndex === index
          ? { ...row, values: { ...row.values, [key]: value } }
          : row,
      ),
    );
  }

  return (
    <section className="card">
      <h3>{title}</h3>
      <p className="muted small">{hint}</p>
      {extra}

      {rows.length === 0 ? (
        <p className="muted">Пока пусто. Добавьте первую строку.</p>
      ) : (
        <div className="sheet-table-wrap">
          <table className="sheet-table sheet-table--editor">
            <thead>
              <tr>
                {fields.map((field) => (
                  <th key={field.key}>{field.label}</th>
                ))}
                <th aria-label="Действия" />
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => {
                const locked = row.values.source === "granted";
                const catalogLocked = Boolean(row.values.catalog_item_id);
                return (
                  <tr key={row.uid}>
                    {fields.map((field) => (
                      <td key={field.key}>
                        {field.type === "readonly" ? (
                          <span
                            className={
                              field.wide
                                ? "sheet-readonly sheet-readonly--wide"
                                : "sheet-readonly"
                            }
                            title={row.values[field.key] ?? ""}
                          >
                            {row.values[field.key] || "—"}
                          </span>
                        ) : (
                          <input
                            type={field.type}
                            value={row.values[field.key] ?? ""}
                            min={field.min}
                            max={field.max}
                            maxLength={field.maxLength}
                            disabled={
                              pending ||
                              locked ||
                              (catalogLocked &&
                                (field.key === "name" ||
                                  field.key === "level"))
                            }
                            onChange={(event) =>
                              updateCell(index, field.key, event.target.value)
                            }
                          />
                        )}
                      </td>
                    ))}
                    <td>
                      {locked ? (
                        <span className="badge">выдано сервером</span>
                      ) : (
                        <button
                          className="button ghost danger"
                          type="button"
                          disabled={pending}
                          onClick={() =>
                            onRowsChange(
                              rows.filter(
                                (_row, rowIndex) => rowIndex !== index,
                              ),
                            )
                          }
                        >
                          Удалить
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <div className="button-row">
        <button
          className="button ghost"
          type="button"
          disabled={
            pending ||
            rows.filter((row) => row.values.source !== "granted").length >=
              MAX_SHEET_ROWS
          }
          onClick={() => onRowsChange([...rows, makeRow(fields)])}
        >
          Добавить строку
        </button>
        <button
          className="button primary"
          type="button"
          disabled={pending}
          onClick={() => void onSave(rows)}
        >
          {pending ? "Сохраняем..." : saveLabel}
        </button>
      </div>
    </section>
  );
}

export function CatalogPicker({
  categories,
  onAdd,
  disabled,
}: {
  categories: CatalogCategory[];
  onAdd: (item: CatalogItem) => void | Promise<void>;
  disabled: boolean;
}) {
  const [category, setCategory] = useState<CatalogCategory | "">(
    categories[0] ?? "",
  );
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<CatalogItem[]>([]);
  const [searching, setSearching] = useState(false);
  const [searched, setSearched] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const requestRef = useRef(0);

  function resetResults() {
    requestRef.current += 1;
    setItems([]);
    setSearched(false);
    setSearchError(null);
    setSearching(false);
  }

  async function search() {
    const token = ++requestRef.current;
    setSearching(true);
    setSearchError(null);
    try {
      const result = await api.catalog({
        category: category || undefined,
        q: query.trim() || undefined,
        limit: category ? 20 : 100,
      });
      if (token !== requestRef.current) {
        return;
      }
      setItems(
        result.items
          .filter((item) => categories.includes(item.category))
          .slice(0, 20),
      );
      setSearched(true);
    } catch (failure) {
      if (token === requestRef.current) {
        setSearchError(errorMessage(failure));
      }
    } finally {
      if (token === requestRef.current) {
        setSearching(false);
      }
    }
  }

  return (
    <div className="catalog-picker">
      <h4>Добавить из каталога SRD</h4>
      <div className="button-row">
        <select
          value={category}
          aria-label="Категория каталога"
          disabled={disabled || searching}
          onChange={(event) => {
            resetResults();
            setCategory(event.target.value as CatalogCategory | "");
          }}
        >
          {categories.length > 1 && (
            <option value="">Все категории</option>
          )}
          {categories.map((key) => (
            <option key={key} value={key}>
              {CATEGORY_LABELS[key]}
            </option>
          ))}
        </select>
        <input
          value={query}
          placeholder="Название (англ.)"
          aria-label="Поиск по каталогу"
          maxLength={120}
          disabled={disabled || searching}
          onChange={(event) => {
            resetResults();
            setQuery(event.target.value);
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              void search();
            }
          }}
        />
        <button
          className="button ghost"
          type="button"
          disabled={disabled || searching}
          onClick={() => void search()}
        >
          {searching ? "Ищем..." : "Найти"}
        </button>
      </div>
      {searchError && <p className="alert error">{searchError}</p>}
      {searched && items.length === 0 && (
        <p className="muted small">
          Ничего не найдено. Каталог мог не быть импортирован на сервере.
        </p>
      )}
      {items.length > 0 && (
        <ul className="catalog-results">
          {items.map((item) => (
            <li key={item.id}>
              <span>
                {item.name}
                <small className="muted">
                  {" "}
                  {catalogCategoryLabel(item.category)}
                  {catalogItemDetails(item).map((detail, index) => (
                    <span key={`${detail}-${index}`}> · {detail}</span>
                  ))}
                </small>
              </span>
              <button
                className="button ghost"
                type="button"
                disabled={disabled || searching}
                aria-label={`Добавить ${item.name}`}
                onClick={() => void onAdd(item)}
              >
                Добавить
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const DERIVED_ABILITY_LABELS: Record<DerivedAttack["ability"], string> = {
  strength: "Сила",
  dexterity: "Ловкость",
  intelligence: "Интеллект",
  wisdom: "Мудрость",
  charisma: "Харизма",
};

export function DerivedAttackList({ attacks }: { attacks: DerivedAttack[] }) {
  return (
    <div className="derived-attacks">
      <h4>Атаки из каталога (рассчитано сервером)</h4>
      {attacks.length === 0 ? (
        <p className="muted small">
          Связанных с каталогом атак нет. Добавьте оружие в инвентарь или
          заклинание с броском атаки в список заклинаний и сохраните лист.
        </p>
      ) : (
        <div className="sheet-table-wrap">
          <table className="sheet-table">
            <thead>
              <tr>
                <th>Название</th>
                <th>Тип</th>
                <th>Бонус</th>
                <th>Урон</th>
                <th>Характеристика</th>
                <th>Черты</th>
              </tr>
            </thead>
            <tbody>
              {attacks.map((attack, index) => (
                <tr
                  key={`${attack.catalog_item_id ?? attack.name}-${index}`}
                >
                  <td>{attack.name}</td>
                  <td>{attack.kind === "spell" ? "Заклинание" : "Оружие"}</td>
                  <td>
                    {attack.attack_bonus >= 0 ? "+" : ""}
                    {attack.attack_bonus}
                  </td>
                  <td>{attack.damage}</td>
                  <td>{DERIVED_ABILITY_LABELS[attack.ability]}</td>
                  <td>{attack.applied_feats?.join(", ") || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
