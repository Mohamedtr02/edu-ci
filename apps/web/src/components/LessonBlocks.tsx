"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import LatexText, { MacrosContext } from "./LatexText";
import QuestionInput, { blockKind, isAnswered, type Answer } from "./QuestionInput";
import TutorChat from "./TutorChat";
import { Badge, ErrorBox } from "./ui";

export type Block =
  | { type: "heading"; level: number; text: string; line: number }
  | { type: "paragraph"; content: string; line: number }
  | { type: "bloc"; kind: string; label: string; title: string | null; content: string; line: number; items?: Block[] }
  | Question
  | { type: "tikz"; figure: number; source: string; caption: string | null; line: number }
  | { type: "image"; path: string; width: string | null; caption: string | null; asset_id?: number | null; alt?: string; line: number }
  | { type: "raw"; env: string; content: string; line: number }
  /** Correction détaillée d'un exercice : contenu absent (locked) tant que l'élève n'a pas répondu aux questions liées. */
  | { type: "correction"; index: number; questions: string[]; locked?: boolean; items?: Block[]; content?: string; line: number }
  | { type: "exercice"; uid: string; number: number; title: string | null; level: string | null; auto_id?: boolean; items: Block[]; line: number }
  /** Sous-question : réponse attendue et critères présents seulement pour l'équipe pédagogique. */
  | { type: "sousquestion"; uid: string; label: string; format: "qcm" | "autoeval"; bareme?: string | null; items: Block[]; answer?: string | null; criteria?: string[]; qcm_keys: string[]; self_check?: SelfCheckState; line: number };

type SelfCheckState = { revealed: boolean; total: number; answer?: string | null; criteria?: string[]; checked?: number[] | null; submitted?: boolean };

type QuestionBase = { key: string; index: number; statement: string; difficulty?: number; hints?: string[]; correction?: string | null; shared_correction?: number; exercise_id?: number | null; exercise?: string | null; subquestion?: string | null; line: number };
export type Question =
  | (QuestionBase & { type: "qcm"; choices: { text: string; correct?: boolean }[]; multi?: boolean; scoring?: string })
  | (QuestionBase & { type: "vraifaux"; answer?: string })
  | (QuestionBase & { type: "numerique"; answer?: string; tolerance?: string; unit?: string })
  | (QuestionBase & { type: "courte"; accepted?: string[] })
  | (QuestionBase & { type: "etapes"; choices: { text: string }[]; steps?: string[] });

interface Props {
  blocks: Block[];
  macros?: Record<string, string>;
  /** Compilation dont on affiche les figures TikZ (SVG), si disponible. */
  build?: { id: number; figures: boolean[] } | null;
  /** Élève : QCM interactifs (corrigés par le serveur). */
  interactive?: boolean;
  lessonId?: number;
  onLineClick?: (line: number) => void;
  /** Éditeur : figures TikZ compilées seules pour l'aperçu (prioritaires sur celles de la compilation PDF). */
  previewFigures?: PreviewFigure[];
  /** Élève : appelé quand une réponse débloque une correction détaillée (la page recharge la leçon). */
  onCorrectionUnlocked?: () => void;
}

export type PreviewFigure = { key: string | null; status: "pending" | "ready" | "error" | "disabled"; error: string | null; waiting?: number };

type Result = { is_correct: boolean; score: number; explanation: string; correction_unlocked?: number | null; correct_index?: number; correct_indexes?: number[]; correct_order?: number[]; value?: string; unit?: string; accepted?: string[] };

function waitLabel(seconds?: number): string {
  if (!seconds || seconds < 5) return "";
  const t = seconds < 60 ? `${seconds} s` : `${Math.floor(seconds / 60)} min ${String(seconds % 60).padStart(2, "0")}`;
  return seconds < 45 ? ` (${t})` : ` (${t} — le service de compilation gratuit peut mettre quelques minutes, surtout à son réveil)`;
}

/** Ce que l'enseignant voit (réponse attendue) ; l'élève ne reçoit jamais ces champs avant sa tentative. */
function staffAnswer(b: Question): string | null {
  if (b.type === "qcm") return null; // affichée en vert dans les choix
  if (b.type === "vraifaux") return b.answer ? `Réponse : ${b.answer}` : null;
  if (b.type === "etapes") return b.steps ? `Bon ordre : ${b.steps.map((st, k) => `${k + 1}. ${st}`).join("  ")}` : null;
  if (b.type === "numerique") return b.answer !== undefined ? `Réponse attendue : ${b.answer}${b.unit ? ` ${b.unit}` : ""} (tolérance ${b.tolerance})` : null;
  return b.accepted ? `Réponses acceptées : ${b.accepted.join(" ; ")}` : null;
}

function QuestionBlock({ b, interactive, lessonId, onCorrectionUnlocked }: { b: Question; interactive?: boolean; lessonId?: number; onCorrectionUnlocked?: () => void }) {
  const kind = blockKind(b);
  const [value, setValue] = useState<Answer | undefined>(undefined);
  const [result, setResult] = useState<Result | null>(null);
  const [hints, setHints] = useState<{ list: string[]; available: number } | null>(null);
  const [help, setHelp] = useState(false);
  const { run, busy, error } = useAction();
  const choices = b.type === "qcm" || b.type === "etapes" ? b.choices.map((c) => c.text) : [];
  const staff = b.type === "qcm" ? b.choices.some((c) => c.correct !== undefined) : staffAnswer(b) !== null || b.hints !== undefined;
  const staffCorrect = b.type === "qcm" && staff ? { indexes: b.choices.flatMap((c, i) => (c.correct ? [i] : [])) } : undefined;
  const canAnswer = interactive && !!b.exercise_id && !result;
  const submit = (v: Answer) =>
    run(async () => {
      const r = await api<Result>(`/exercises/${b.exercise_id}/attempt`, { body: { response: v } });
      setResult(r);
      if (r.correction_unlocked) onCorrectionUnlocked?.(); // la correction détaillée de l'exercice est maintenant envoyée
    });
  const nextHint = () =>
    run(async () => {
      const level = (hints?.list.length ?? 0) + 1;
      const r = await api<{ hints: string[]; available: number }>(`/exercises/${b.exercise_id}/hints`, { query: { level } });
      setHints({ list: r.hints, available: r.available });
    });
  const correctFor = result ? { index: result.correct_index ?? null, indexes: result.correct_indexes, order: result.correct_order } : staffCorrect;

  return (
    <section className="card stack tight lx-qcm">
      <div className="row between">
        <strong>{b.subquestion ? "QCM" : `Question ${b.index}`}</strong>
        {b.difficulty && b.difficulty > 1 && <span className="small muted">Difficulté {"★".repeat(b.difficulty)}</span>}
      </div>
      <div><LatexText text={b.statement} /></div>
      <QuestionInput
        kind={kind}
        choices={choices}
        unit={b.type === "numerique" ? b.unit : undefined}
        value={value}
        label={`Réponse à la question ${b.index}`}
        disabled={!canAnswer || busy}
        correct={correctFor}
        onChange={(v) => {
          setValue(v);
          if (kind === "qcm" || kind === "vrai_faux") submit(v); // un clic suffit
        }}
      />
      {canAnswer && (kind === "qcm_multi" || kind === "numerique" || kind === "courte" || kind === "ordre") && (
        <div><button className="btn primary sm" disabled={busy || !isAnswered(kind, value)} onClick={() => value !== undefined && submit(value)}>Valider</button></div>
      )}
      <ErrorBox message={error} />
      {result && (
        <div className={`alert ${result.is_correct ? "success" : "info"}`}>
          <strong>{result.is_correct ? "Bonne réponse !" : result.score > 0 ? `Réponse partiellement juste (${Math.round(result.score * 100)} %).` : "Pas tout à fait."}</strong>{" "}
          {!result.is_correct && result.value !== undefined && <>Réponse attendue : {result.value}{result.unit ? ` ${result.unit}` : ""}. </>}
          {!result.is_correct && result.accepted && <>Réponse attendue : {result.accepted[0]}. </>}
          {result.explanation && <LatexText text={result.explanation} />}
          {b.shared_correction && (result.correction_unlocked ? " La correction détaillée est sous l'exercice." : " La correction détaillée s'affichera sous l'exercice quand tu auras répondu à toutes ses questions.")}
        </div>
      )}
      {staff && (
        <div className="small muted">
          {staffAnswer(b) && <div>{staffAnswer(b)}</div>}
          {b.hints?.map((h, n) => <div key={n}>Indice {n + 1} : <LatexText text={h} /></div>)}
          {b.correction && <div>Correction : <LatexText text={b.correction} /></div>}
        </div>
      )}
      {interactive && b.exercise_id && !result && (
        <div className="stack tight">
          {hints?.list.map((h, n) => <div key={n} className="alert info small"><strong>Indice {n + 1}</strong> — <LatexText text={h} /></div>)}
          <div className="row">
            {(hints === null || hints.list.length < hints.available) && (
              <button className="btn sm" disabled={busy} onClick={nextHint}>{hints === null ? "Un indice ?" : `Indice ${hints.list.length + 1}`}</button>
            )}
            {hints !== null && hints.list.length >= hints.available && (
              <button className="btn sm ghost" onClick={() => setHelp(!help)}>{help ? "Masquer l'aide" : hints.available === 0 ? "Demander de l'aide au tuteur" : "Toujours bloqué ? Aide personnalisée"}</button>
            )}
          </div>
          {help && <TutorChat lessonId={lessonId} exerciseId={b.exercise_id} placeholder="Explique où tu bloques…" />}
        </div>
      )}
    </section>
  );
}

/** Auto-évaluation guidée d'une démonstration : l'élève rédige sur son cahier, révèle la réponse attendue et les
 * critères, puis coche ceux qu'il a atteints. Enregistré pour le suivi ; ce n'est pas une note. */
function SelfCheck({ lessonId, uid, initial }: { lessonId: number; uid: string; initial: SelfCheckState }) {
  const [state, setState] = useState<SelfCheckState>(initial);
  const [checked, setChecked] = useState<number[]>(initial.checked ?? []);
  const { run, busy, error } = useAction();
  const path = `/lessons/${lessonId}/self-check/${encodeURIComponent(uid)}`;
  if (!state.revealed)
    return (
      <div className="stack tight">
        <span className="small muted">Rédige ta démonstration sur ton cahier, puis compare-la avec la réponse attendue.</span>
        <ErrorBox message={error} />
        <div><button className="btn sm" disabled={busy} onClick={() => run(async () => setState(await api<SelfCheckState>(`${path}/reveal`, { method: "POST" })))}>J&apos;ai rédigé : voir la réponse attendue</button></div>
      </div>
    );
  const criteria = state.criteria ?? [];
  return (
    <div className="card flat stack tight lx-selfcheck">
      {state.answer && <div><strong className="small">Réponse attendue :</strong> <LatexText text={state.answer} /></div>}
      {criteria.length > 0 && (
        <>
          <strong className="small">Coche ce que ta rédaction contient :</strong>
          {criteria.map((c, k) => (
            <label key={k} className="row small" style={{ gap: 6, alignItems: "flex-start", flexWrap: "nowrap" }}>
              <input type="checkbox" checked={checked.includes(k)} onChange={(e) => setChecked(e.target.checked ? [...checked, k] : checked.filter((x) => x !== k))} />
              <span><LatexText text={c} /></span>
            </label>
          ))}
          <ErrorBox message={error} />
          <div className="row">
            <button className="btn sm primary" disabled={busy} onClick={() => run(async () => setState(await api<SelfCheckState>(path, { method: "PUT", body: { checked } })))}>Enregistrer mon auto-évaluation</button>
            {state.submitted && <span className="small muted">Enregistré : {state.checked?.length ?? 0}/{state.total} critère(s) atteint(s).</span>}
          </div>
        </>
      )}
      <span className="small muted">Compare aussi avec la correction détaillée de l&apos;exercice. Cette auto-évaluation aide ton suivi, elle ne compte pas comme une note.</span>
    </div>
  );
}

export default function LessonBlocks({ blocks, macros = {}, build, interactive, lessonId, onLineClick, previewFigures, onCorrectionUnlocked }: Props) {
  const clickable = (line: number) => (onLineClick ? { onClick: () => onLineClick(line), style: { cursor: "pointer" }, title: `Ligne ${line} du source` } : {});
  return (
    <MacrosContext.Provider value={macros}>
      <div className="lx">
        {blocks.map(function render(b: Block, n: number): React.ReactNode {
          switch (b.type) {
            case "heading": {
              const H = b.level === 1 ? "h2" : "h3";
              return <H key={n} className="lx-h" {...clickable(b.line)}><LatexText text={b.text} /></H>;
            }
            case "paragraph":
              return <div key={n} className="lx-par" {...clickable(b.line)}><LatexText text={b.content} block /></div>;
            case "bloc":
              return (
                <section key={n} className={`lx-bloc lx-${b.kind}`} {...clickable(b.line)}>
                  <div className="lx-bloc-title">{b.label}{b.title && <> — <LatexText text={b.title} /></>}</div>
                  {b.items ? <div className="lx-bloc-items">{b.items.map(render)}</div> : <LatexText text={b.content} block />}
                </section>
              );
            case "qcm":
            case "vraifaux":
            case "numerique":
            case "courte":
            case "etapes":
              return <QuestionBlock key={n} b={b} interactive={interactive} lessonId={lessonId} onCorrectionUnlocked={onCorrectionUnlocked} />;
            case "exercice":
              return (
                <section key={n} className="lx-exercice" {...clickable(b.line)}>
                  <div className="lx-exo-title">
                    Exercice {b.number}{b.title && <> — <LatexText text={b.title} /></>}
                    {b.level && <span className="badge" style={{ marginLeft: 8 }}>{b.level}</span>}
                  </div>
                  <div className="lx-bloc-items">{b.items.map(render)}</div>
                </section>
              );
            case "sousquestion":
              return (
                <div key={n} className="lx-subq" {...clickable(b.line)}>
                  <div className="lx-subq-head">
                    <strong>{b.label})</strong>
                    {b.format === "autoeval" && <span className="badge warn">À rédiger</span>}
                  </div>
                  <div className="lx-bloc-items">{b.items.map(render)}</div>
                  {b.format === "autoeval" && b.answer === undefined && (b.self_check && interactive && lessonId
                    ? <SelfCheck lessonId={lessonId} uid={b.uid} initial={b.self_check} />
                    : <div className="small muted">Rédige ta réponse sur ton cahier, puis compare-la avec la correction de l&apos;exercice.</div>)}
                  {b.answer !== undefined && (b.answer || (b.criteria?.length ?? 0) > 0) && (  // équipe pédagogique
                    <div className="small muted">
                      {b.answer && <div>Réponse attendue : <LatexText text={b.answer} /></div>}
                      {b.criteria?.map((c, k) => <div key={k}>Critère : <LatexText text={c} /></div>)}
                    </div>
                  )}
                </div>
              );
            case "correction": {
              const count = b.questions.length;
              if (b.locked)
                return (
                  <div key={n} className="lx-correction locked small" {...clickable(b.line)}>
                    🔒 Correction détaillée : réponds d&apos;abord {count > 1 ? `aux ${count} questions` : "à la question"} de l&apos;exercice.
                  </div>
                );
              const body = <div className="lx-bloc-items">{(b.items ?? []).map(render)}</div>;
              if (b.locked === false)  // élève : correction débloquée, à ouvrir quand il le souhaite
                return (
                  <details key={n} className="lx-correction">
                    <summary>Voir la correction détaillée</summary>
                    {body}
                  </details>
                );
              return (  // équipe pédagogique (éditeur, page de la leçon)
                <section key={n} className="lx-correction" {...clickable(b.line)}>
                  <div className="lx-bloc-title">Correction détaillée <span className="small muted">— visible par l&apos;élève {count ? `après ses réponses aux questions ${b.questions.map((k) => k.slice(1)).join(", ")}` : "à la demande (aucune question liée)"}</span></div>
                  {body}
                </section>
              );
            }
            case "tikz": {
              const pf = previewFigures?.[b.figure];
              if (pf && pf.status !== "disabled") {
                return (
                  <figure key={n} className="lx-figure" {...clickable(b.line)}>
                    {pf.status === "ready" && pf.key ? <img src={`/api/v1/latex/figures/${pf.key}`} alt={b.caption || `Figure ${b.figure + 1}`} />
                      : pf.status === "error" ? <div className="lx-placeholder lx-fig-error">Figure {b.figure + 1} : erreur LaTeX — {pf.error}</div>
                      : <div className="lx-placeholder">Figure {b.figure + 1} en préparation…{waitLabel(pf.waiting)}</div>}
                    {b.caption && <figcaption><LatexText text={b.caption} /></figcaption>}
                  </figure>
                );
              }
              const ready = build && build.figures[b.figure];
              return (
                <figure key={n} className="lx-figure" {...clickable(b.line)}>
                  {ready ? <img src={`/api/v1/builds/${build!.id}/figures/${b.figure}`} alt={b.caption || `Figure ${b.figure + 1}`} />
                    : <div className="lx-placeholder">Figure TikZ {b.figure + 1} : visible après « Compiler le PDF ».</div>}
                  {b.caption && <figcaption><LatexText text={b.caption} /></figcaption>}
                </figure>
              );
            }
            case "image":
              return (
                <figure key={n} className="lx-figure" {...clickable(b.line)}>
                  {b.asset_id ? <img src={`/api/v1/lesson-assets/${b.asset_id}`} alt={b.alt || b.caption || b.path} style={{ maxWidth: "100%", width: b.width?.includes("cm") ? `${parseFloat(b.width) * 38}px` : undefined }} />
                    : <div className="lx-placeholder">Image manquante : {b.path}</div>}
                  {b.caption && <figcaption><LatexText text={b.caption} /></figcaption>}
                </figure>
              );
            case "raw":
              return (
                <div key={n} className="lx-rawblock" {...clickable(b.line)}>
                  <Badge kind="warn">{b.env}</Badge> <span className="small muted">Non affiché dans l&apos;aperçu (visible dans le PDF).</span>
                  <pre>{b.content}</pre>
                </div>
              );
          }
        })}
      </div>
    </MacrosContext.Provider>
  );
}
