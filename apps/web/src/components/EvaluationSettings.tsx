"use client";
import { Field } from "./ui";

/** Paramètres d'une évaluation (voir backend/app/services/evaluations.py). */
export interface EvalSettings {
  kind: string;
  opens_at: string; // « AAAA-MM-JJTHH:MM » (heure de Côte d'Ivoire = UTC)
  closes_at: string;
  max_attempts: string; // "0" = illimité
  results_visibility: string;
  corrections_visibility: string;
  hints_allowed: boolean;
}

export const KIND_LABELS: Record<string, string> = {
  interrogation: "Interrogation",
  devoir: "Devoir",
  examen_blanc: "Examen blanc",
  evaluation: "Évaluation de chapitre",
  entrainement: "Entraînement",
};
const RESULTS: Record<string, string> = {
  immediate: "Dès que l'élève rend sa copie",
  after_close: "Après la fermeture",
  manual: "Quand je publie les notes",
};
const CORRECTIONS: Record<string, string> = {
  immediate: "Avec la note",
  after_close: "Après la fermeture",
  never: "Jamais",
};
export const STATE_LABELS: Record<string, { label: string; kind?: "ok" | "warn" | "bad" }> = {
  a_venir: { label: "À venir", kind: "warn" },
  ouvert: { label: "Ouvert", kind: "ok" },
  ferme: { label: "Fermé" },
};

export function defaultSettings(kind = "examen_blanc"): EvalSettings {
  const training = kind === "entrainement";
  return { kind, opens_at: "", closes_at: "", max_attempts: training ? "0" : "1", results_visibility: "immediate", corrections_visibility: "immediate", hints_allowed: training };
}

export function settingsFrom(exam: any): EvalSettings {
  return {
    kind: exam.kind,
    opens_at: exam.opens_at ? exam.opens_at.slice(0, 16) : "",
    closes_at: exam.closes_at ? exam.closes_at.slice(0, 16) : "",
    max_attempts: String(exam.max_attempts),
    results_visibility: exam.results_visibility,
    corrections_visibility: exam.corrections_visibility,
    hints_allowed: exam.hints_allowed,
  };
}

/** Corps JSON envoyé à l'API (dates vides = sans limite). */
export function settingsBody(s: EvalSettings, withKind = true) {
  return {
    ...(withKind ? { kind: s.kind } : {}),
    opens_at: s.opens_at ? `${s.opens_at}:00` : null,
    closes_at: s.closes_at ? `${s.closes_at}:00` : null,
    max_attempts: Number(s.max_attempts || 0),
    results_visibility: s.results_visibility,
    corrections_visibility: s.corrections_visibility,
    hints_allowed: s.hints_allowed,
  };
}

export default function EvaluationSettingsFields({ value, onChange, showKind = true }: { value: EvalSettings; onChange: (v: EvalSettings) => void; showKind?: boolean }) {
  const set = (patch: Partial<EvalSettings>) => onChange({ ...value, ...patch });
  return (
    <div className="stack tight">
      <div className="form-grid">
        {showKind && (
          <Field label="Type">
            {(id) => (
              <select id={id} value={value.kind} onChange={(e) => onChange({ ...defaultSettings(e.target.value), opens_at: value.opens_at, closes_at: value.closes_at })}>
                {Object.entries(KIND_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </select>
            )}
          </Field>
        )}
        <Field label="Tentatives" hint="0 = illimité">{(id) => <input id={id} type="number" min={0} max={20} value={value.max_attempts} onChange={(e) => set({ max_attempts: e.target.value })} />}</Field>
        <Field label="Ouverture (facultatif)">{(id) => <input id={id} type="datetime-local" value={value.opens_at} onChange={(e) => set({ opens_at: e.target.value })} />}</Field>
        <Field label="Fermeture (facultatif)">{(id) => <input id={id} type="datetime-local" value={value.closes_at} onChange={(e) => set({ closes_at: e.target.value })} />}</Field>
        <Field label="Note visible">{(id) => <select id={id} value={value.results_visibility} onChange={(e) => set({ results_visibility: e.target.value })}>{Object.entries(RESULTS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>}</Field>
        <Field label="Correction visible">{(id) => <select id={id} value={value.corrections_visibility} onChange={(e) => set({ corrections_visibility: e.target.value })}>{Object.entries(CORRECTIONS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>}</Field>
      </div>
      <label className="checkbox"><input type="checkbox" checked={value.hints_allowed} onChange={(e) => set({ hints_allowed: e.target.checked })} /> Indices autorisés pendant l&apos;évaluation</label>
    </div>
  );
}
