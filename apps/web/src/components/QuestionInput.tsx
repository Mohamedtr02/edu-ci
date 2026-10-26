"use client";
import LatexText from "./LatexText";

/** Types de questions corrigés automatiquement par le serveur (voir backend/app/services/grading.py). */
export type Kind = "qcm" | "qcm_multi" | "vrai_faux" | "numerique" | "courte" | "ordre";
export type Answer = number | number[] | string;

/** Type d'exercice à partir d'un bloc de leçon LaTeX. */
export function blockKind(b: { type: string; multi?: boolean }): Kind {
  if (b.type === "qcm") return b.multi ? "qcm_multi" : "qcm";
  if (b.type === "vraifaux") return "vrai_faux";
  if (b.type === "etapes") return "ordre";
  return b.type as Kind;
}

export function isAnswered(kind: Kind, value: Answer | undefined): boolean {
  if (value === undefined || value === null) return false;
  if (kind === "qcm_multi") return Array.isArray(value) && value.length > 0;
  if (kind === "ordre") return Array.isArray(value); // au moins une étape déplacée (l'ordre présenté n'est jamais le bon)
  if (kind === "numerique" || kind === "courte") return String(value).trim() !== "";
  return true;
}

interface Props {
  kind: Kind;
  choices: string[];
  unit?: string;
  value: Answer | undefined;
  onChange: (v: Answer) => void;
  disabled?: boolean;
  /** Après correction : bonnes réponses à colorer ; pour des étapes, le bon ordre (positions présentées). */
  correct?: { index?: number | null; indexes?: number[]; order?: number[] };
  label: string;
}

export default function QuestionInput({ kind, choices, unit, value, onChange, disabled, correct, label }: Props) {
  if (kind === "ordre") return <OrderInput choices={choices} value={value} onChange={onChange} disabled={disabled} correct={correct?.order} label={label} />;
  if (kind === "numerique" || kind === "courte") {
    return (
      <div className="row" style={{ flexWrap: "nowrap", maxWidth: 360 }}>
        <input
          aria-label={label}
          inputMode={kind === "numerique" ? "decimal" : "text"}
          placeholder={kind === "numerique" ? "Ex. 4,5" : "Ta réponse"}
          value={value === undefined ? "" : String(value)}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
        />
        {unit && <span>{unit}</span>}
      </div>
    );
  }
  const options = kind === "vrai_faux" ? ["Vrai", "Faux"] : choices;
  const multi = kind === "qcm_multi";
  const selected = (i: number) => (multi ? Array.isArray(value) && value.includes(i) : value === i);
  return (
    <div className="stack tight" role={multi ? "group" : "radiogroup"} aria-label={label}>
      {multi && <span className="small muted">Plusieurs réponses possibles.</span>}
      {options.map((c, i) => {
        let cls = `choice ${selected(i) ? "selected" : ""}`;
        if (correct) {
          const good = correct.indexes ? correct.indexes.includes(i) : correct.index === i;
          cls = `choice ${good ? "right" : selected(i) ? "wrong" : ""}`;
        }
        return (
          <button
            key={i}
            type="button"
            role={multi ? "checkbox" : "radio"}
            aria-checked={selected(i)}
            className={cls}
            disabled={disabled}
            onClick={() => {
              if (!multi) return onChange(i);
              const cur = Array.isArray(value) ? value : [];
              onChange(cur.includes(i) ? cur.filter((x) => x !== i) : [...cur, i].sort((a, b) => a - b));
            }}
          >
            <strong>{multi ? (selected(i) ? "☑" : "☐") : `${String.fromCharCode(65 + i)}.`}</strong> <span><LatexText text={c} /></span>
          </button>
        );
      })}
    </div>
  );
}

/** Démonstration à étapes : l'élève remet les étapes dans l'ordre (boutons ↑ ↓, utilisables au doigt).
 * Valeur : positions des étapes telles que présentées, dans l'ordre choisi. */
function OrderInput({ choices, value, onChange, disabled, correct, label }: {
  choices: string[]; value: Answer | undefined; onChange: (v: Answer) => void; disabled?: boolean; correct?: number[]; label: string;
}) {
  const order = Array.isArray(value) && value.length === choices.length ? value : choices.map((_, i) => i);
  const move = (k: number, delta: number) => {
    const next = [...order];
    [next[k], next[k + delta]] = [next[k + delta], next[k]];
    onChange(next);
  };
  return (
    <div className="stack tight" aria-label={label}>
      {!correct && <span className="small muted">Remets les étapes dans l&apos;ordre de la démonstration, puis valide.</span>}
      <ol className="order-list">
        {order.map((pos, k) => {
          const state = correct ? (correct[k] === pos ? "right" : "wrong") : "";
          return (
            <li key={pos} className={`choice ${state}`}>
              <span className="order-num">{k + 1}</span>
              <span className="grow"><LatexText text={choices[pos]} /></span>
              {!disabled && !correct && (
                <span className="order-moves">
                  <button type="button" className="btn sm ghost" disabled={k === 0} onClick={() => move(k, -1)} aria-label={`Monter l'étape ${k + 1}`}>↑</button>
                  <button type="button" className="btn sm ghost" disabled={k === order.length - 1} onClick={() => move(k, 1)} aria-label={`Descendre l'étape ${k + 1}`}>↓</button>
                </span>
              )}
            </li>
          );
        })}
      </ol>
      {correct && correct.some((pos, k) => order[k] !== pos) && (
        <div className="small">
          <strong>Bon ordre :</strong>
          <ol style={{ margin: "0.2rem 0 0", paddingLeft: "1.2rem" }}>{correct.map((pos) => <li key={pos}><LatexText text={choices[pos]} /></li>)}</ol>
        </div>
      )}
    </div>
  );
}
