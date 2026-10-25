"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import LessonBlocks from "@/components/LessonBlocks";
import TutorChat from "@/components/TutorChat";
import { Badge, ErrorBox, Loading, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction, useApi } from "@/lib/hooks";
import { SpeakButton } from "@/lib/speech";

/** Texte du cours lu à voix haute : titres, paragraphes et blocs (sans les questions, à faire soi-même). */
function lessonSpeech(data: any): string {
  if (data.format !== "latex") return `${data.title}. ${data.content}`;
  const parts = [data.title + "."];
  for (const b of data.blocks ?? []) {
    if (b.type === "heading") parts.push(`${b.text}.`);
    else if (b.type === "paragraph") parts.push(b.content);
    else if (b.type === "bloc") parts.push(`${b.label}${b.title ? `, ${b.title}` : ""}. ${b.content}`);
  }
  return parts.join(" ");
}

type Result = { is_correct: boolean; correct_index: number; explanation: string; chosen: number };

export default function LessonPage() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const { data, error, loading, reload } = useApi<any>(`/lessons/${id}`);
  const [results, setResults] = useState<Record<number, Result>>({});
  const [help, setHelp] = useState<number | null | "lesson">(null);
  const { run, busy, error: actErr } = useAction();
  const student = user?.role === "student";

  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return null;

  async function answer(exId: number, idx: number) {
    await run(async () => {
      const r = await api<Omit<Result, "chosen">>(`/exercises/${exId}/attempt`, { body: { chosen_index: idx } });
      setResults((prev) => ({ ...prev, [exId]: { ...r, chosen: idx } }));
    });
  }

  return (
    <>
      <PageHead
        title={data.title}
        subtitle={data.course.title}
        actions={
          <>
            <SpeakButton text={lessonSpeech(data)} label="Écouter la leçon" />
            {data.format === "latex" && data.build?.status === "ready" && <a className="btn sm" href={`/api/v1/builds/${data.build.id}/pdf`} target="_blank" rel="noreferrer">PDF</a>}
            {!data.course.validated ? <Badge kind="warn">Contenu non validé par un enseignant</Badge> : <Badge kind="ok">Validé</Badge>}
          </>
        }
      />
      {data.format === "latex" ? (
        <article className="card">
          <LessonBlocks blocks={data.blocks} macros={data.meta?.macros} build={data.build?.status === "ready" ? data.build : null} interactive={student} lessonId={data.id} onCorrectionUnlocked={reload} />
        </article>
      ) : (
        <article className="card lesson">
          {data.content.split(/\n\s*\n/).map((para: string, i: number) => (
            <p key={i} style={{ whiteSpace: "pre-wrap" }}>{para}</p>
          ))}
        </article>
      )}
      <div className="row between mt">
        {data.prev_lesson_id ? <Link className="btn" href={`/lessons/${data.prev_lesson_id}`}>← Précédente</Link> : <span />}
        <Link href={data.prev_lesson_id || data.next_lesson_id ? `/courses/${data.course.id}` : "/courses"}>{data.prev_lesson_id || data.next_lesson_id ? "Sommaire du cours" : "Tous les cours"}</Link>
        {data.next_lesson_id ? <Link className="btn" href={`/lessons/${data.next_lesson_id}`}>Suivante →</Link> : <span />}
      </div>

      {student && (
        <section className="card mt">
          <div className="row between">
            <h2>Demander de l&apos;aide</h2>
            <button className="btn sm" onClick={() => setHelp(help === "lesson" ? null : "lesson")}>{help === "lesson" ? "Fermer" : "Ouvrir le tuteur"}</button>
          </div>
          {help === "lesson" && <TutorChat lessonId={data.id} mode="comprendre" placeholder="Je ne comprends pas…" />}
        </section>
      )}

      {(data.format !== "latex" || data.exercises.length > 0) && <h2 className="mt">Exercices</h2>}
      <ErrorBox message={actErr} />
      {data.format !== "latex" && data.exercises.length === 0 && <p className="muted">Pas d&apos;exercice pour cette leçon.</p>}
      <div className="stack">
        {data.exercises.map((ex: any, n: number) => {
          const res = results[ex.id];
          const last = ex.last_attempt;
          return (
            <section className="card stack" key={ex.id}>
              <div className="row between">
                <strong>Question {n + 1}</strong>
                <span className="small muted">Difficulté {"★".repeat(ex.difficulty)}</span>
              </div>
              <p style={{ margin: 0 }}>{ex.question}</p>
              <div className="stack tight">
                {ex.choices.map((c: string, i: number) => {
                  let cls = "choice";
                  if (res) cls += i === res.correct_index ? " right" : i === res.chosen ? " wrong" : "";
                  else if (!student && ex.correct_index === i) cls += " right";
                  return (
                    <button key={i} className={cls} disabled={!student || !!res || busy} onClick={() => answer(ex.id, i)}>
                      <strong>{String.fromCharCode(65 + i)}.</strong> <span>{c}</span>
                    </button>
                  );
                })}
              </div>
              {res && (
                <div className={`alert ${res.is_correct ? "success" : "info"}`}>
                  <strong>{res.is_correct ? "Bonne réponse !" : "Pas tout à fait."}</strong> {res.explanation}
                </div>
              )}
              {!res && last && <span className="small muted">Dernière tentative : {last.is_correct ? "réussie" : "à retravailler"}</span>}
              {!student && ex.explanation && <p className="small muted">Explication : {ex.explanation}</p>}
              {student && (
                <div>
                  <button className="btn sm" onClick={() => setHelp(help === ex.id ? null : ex.id)}>{help === ex.id ? "Masquer l'aide" : "Un indice ?"}</button>
                  {help === ex.id && <div className="mt"><TutorChat lessonId={data.id} exerciseId={ex.id} placeholder="Demande un indice…" /></div>}
                </div>
              )}
            </section>
          );
        })}
      </div>
    </>
  );
}
