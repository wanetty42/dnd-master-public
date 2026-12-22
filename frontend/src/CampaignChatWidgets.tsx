import {
  combatCardLines,
  rollContestText,
  rollDiceText,
  rollOutcomeText,
  rollTitle,
} from "./campaignChatFormat";
import type { CharacterSummary, CombatPayload, Roll } from "./types";

function D20Die({ value, dimmed = false }: { value: number; dimmed?: boolean }) {
  const tone = value === 20 ? "crit" : value === 1 ? "fumble" : "";
  const classes = ["d20", tone, dimmed ? "dim" : ""].filter(Boolean).join(" ");
  return (
    <span className={classes} aria-hidden="true">
      <span>{value}</span>
    </span>
  );
}

function RollDice({ roll }: { roll: Roll }) {
  if (roll.dice && roll.dice.length > 1) {
    const keptIndex = roll.dice.indexOf(roll.d20);
    return (
      <span className="roll-dice">
        {roll.dice.map((die, index) => (
          <D20Die
            key={`${die}-${index}`}
            value={die}
            dimmed={index !== keptIndex}
          />
        ))}
      </span>
    );
  }
  return <D20Die value={roll.d20} />;
}

export function HpBar({ character }: { character: CharacterSummary }) {
  const maxHp = character.max_hp > 0 ? character.max_hp : 1;
  const ratio = Math.min(1, Math.max(0, character.current_hp / maxHp));
  const tone = ratio > 0.5 ? "" : ratio > 0.25 ? "warn" : "low";
  const tempRatio = Math.min(1 - ratio, character.temp_hp / maxHp);
  return (
    <div
      className="hp-bar"
      title={`Хиты ${character.current_hp}/${character.max_hp}`}
    >
      <span
        className={`hp-fill${tone ? ` ${tone}` : ""}`}
        style={{ width: `${ratio * 100}%` }}
      />
      {character.temp_hp > 0 && (
        <span className="hp-temp" style={{ width: `${tempRatio * 100}%` }} />
      )}
      <span className="hp-label">
        {character.current_hp}/{character.max_hp}
        {character.temp_hp > 0 ? ` +${character.temp_hp}` : ""}
      </span>
    </div>
  );
}

export function RollCard({ roll }: { roll: Roll }) {
  const contestText = rollContestText(roll);
  return (
    <div
      className={`roll-card ${roll.success ? "success" : "failure"}`}
      title="Бросок рассчитан сервером"
    >
      <div className="roll-dice-row">
        <RollDice roll={roll} />
        <div className="roll-info">
          <strong>{rollTitle(roll)}</strong>
          <span>{rollDiceText(roll)}</span>
        </div>
        <span className="roll-outcome">{rollOutcomeText(roll)}</span>
      </div>
      {contestText && <span className="roll-contest">{contestText}</span>}
    </div>
  );
}

export function CombatCard({ combat }: { combat: CombatPayload }) {
  const lines = combatCardLines(combat);
  if (lines.length === 0) {
    return null;
  }
  return (
    <div className="combat-card" title="Боевые события рассчитаны сервером">
      <strong>
        Бой{combat.round !== undefined ? ` · раунд ${combat.round}` : ""}
      </strong>
      <ul>
        {lines.map((line, index) => (
          <li key={`${line}-${index}`}>{line}</li>
        ))}
      </ul>
      {combat.combat_over && <span className="combat-over">Бой завершён</span>}
    </div>
  );
}

export function MemorySection({
  title,
  values,
}: {
  title: string;
  values: string[];
}) {
  return (
    <section className="memory-section">
      <h4>{title}</h4>
      {values.length === 0 ? (
        <p className="muted small">Пока пусто</p>
      ) : (
        <ul>
          {values.map((value, index) => (
            <li key={`${value}-${index}`}>{value}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
