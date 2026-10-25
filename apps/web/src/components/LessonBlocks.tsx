"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import LatexText, { MacrosContext } from "./LatexText";
import TutorChat from "./TutorChat";
import { Badge, ErrorBox } from "./ui";

export type Block =
  | { type: "heading"; level: number; text: string; line: number }
  | { type: "paragraph"; content: string; line: number }
  | { type: "bloc"; kind: string; label: string; title: string | null; content: string; line: number }
  | { type: "qcm"; key: string; index: number; statement: string; choices: { text: string; correct?: boolean }[]; hints?: string[]; hint_count?: number; correction?: string | null; exercise_id?: number | null; line: number }
  | { type: "numerique"; key: string; index: number; statement: string; answer?: string; tolerance?: string; line: number }
  | { type: "tikz"; figure: number; source: string; caption: string | null; line: number }
  | { type: "image"; path: string; width: string | null; caption: string | null; asset_id?: number | null; line: number }
  | { type: "raw"; env: string; content: string; line: number };

interface Props {
  blocks: Block[];
  macros?: Record<string, string>;
  /** Compilation dont on affiche les figures TikZ (SVG), si disponible. */
  build?: { id: number; figures: boolean[] } | null;
  /** Élève : QCM interactifs (corrigés par le serveur). */
  interactive?: boolean;
  lessonId?: number;
  onLineClick?: (line: number) => void;
}

function Qcm({ b, interactive, lessonId }: { b: Extract<Block, { type: "qcm" }>; interactive?: boolean; lessonId?: number }) {
  const [result, setResult] = useState<{ chosen: number; is_correct: boolean; correct_index: number; explanation: string } | null>(null);
  const [help, setHelp] = useState(false);
  const { run, busy, error } = useAction();
  const staff = b.choices.some((c) => c.correct !== undefined);
  const canAnswer = interactive && !!b.exercise_id && !result;
  return (
    <section className="card stack tight lx-qcm">
      <strong>Question {b.index}</strong>
      <div><LatexText text={b.statement} /></div>
      <div className="stack tight">
        {b.choices.map((c, i) => {
          let cls = "choice";
          if (result) cls += i === result.correct_index ? " right" : i === result.chosen ? " wrong" : "";
          else if (staff && c.correct) cls += " right";
          return (
            <button
              key={i}
              className={cls}
              disabled={!canAnswer || busy}
              onClick={() => run(async () => {
                const r = await api<{ is_correct: boolean; correct_index: number; explanation: string }>(`/exercises/${b.exercise_id}/attempt`, { body: { chosen_index: i } });
                setResult({ ...r, chosen: i });
              })}
            >
              <strong>{String.fromCharCode(65 + i)}.</strong> <span><LatexText text={c.text} /></span>
            </button>
          );
        })}
      </div>
      <ErrorBox message={error} />
      {result && (
        <div className={`alert ${result.is_correct ? "success" : "info"}`}>
          <strong>{result.is_correct ? "Bonne réponse !" : "Pas tout à fait."}</strong> {result.explanation && <LatexText text={result.explanation} />}
        </div>
      )}
      {staff && (b.hints?.length || b.correction) && (
        <div className="small muted">
          {b.hints?.map((h, n) => <div key={n}>Indice {n + 1} : <LatexText text={h} /></div>)}
          {b.correction && <div>Correction : <LatexText text={b.correction} /></div>}
        </div>
      )}
      {interactive && !b.exercise_id && <span className="small muted">Question à plusieurs réponses : correction automatique bientôt disponible.</span>}
      {interactive && b.exercise_id && !result && (
        <div>
          <button className="btn sm" onClick={() => setHelp(!help)}>{help ? "Masquer l'aide" : "Un indice ?"}</button>
          {help && <div className="mt"><TutorChat lessonId={lessonId} exerciseId={b.exercise_id} placeholder="Demande un indice…" /></div>}
        </div>
      )}
    </section>
  );
}

export default function LessonBlocks({ blocks, macros = {}, build, interactive, lessonId, onLineClick }: Props) {
  const clickable = (line: number) => (onLineClick ? { onClick: () => onLineClick(line), style: { cursor: "pointer" }, title: `Ligne ${line} du source` } : {});
  return (
    <MacrosContext.Provider value={macros}>
      <div className="lx">
        {blocks.map((b, n) => {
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
                  <LatexText text={b.content} block />
                </section>
              );
            case "qcm":
              return <Qcm key={n} b={b} interactive={interactive} lessonId={lessonId} />;
            case "numerique":
              return (
                <section key={n} className="card stack tight lx-qcm">
                  <strong>Question {b.index}</strong>
                  <div><LatexText text={b.statement} /></div>
                  {b.answer !== undefined ? <span className="small muted">Réponse attendue : {b.answer} (tolérance {b.tolerance})</span>
                    : <span className="small muted">Réponse numérique : correction automatique bientôt disponible.</span>}
                </section>
              );
            case "tikz": {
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
                  {b.asset_id ? <img src={`/api/v1/lesson-assets/${b.asset_id}`} alt={b.caption || b.path} style={{ maxWidth: "100%", width: b.width?.includes("cm") ? `${parseFloat(b.width) * 38}px` : undefined }} />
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
