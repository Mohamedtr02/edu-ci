"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import TutorChat from "@/components/TutorChat";
import { Badge, ErrorBox, Loading, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction, useApi } from "@/lib/hooks";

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
        actions={!data.course.validated ? <Badge kind="warn">Contenu non validé par un enseignant</Badge> : <Badge kind="ok">Validé</Badge>}
      />
      <article className="card lesson">
        {data.content.split(/\n\s*\n/).map((para: string, i: number) => (
          <p key={i} style={{ whiteSpace: "pre-wrap" }}>{para}</p>
        ))}
      </article>
      <div className="row between mt">
        {data.prev_lesson_id ? <Link className="btn" href={`/lessons/${data.prev_lesson_id}`}>← Précédente</Link> : <span />}
        <Link href={`/courses/${data.course.id}`}>Sommaire du cours</Link>
        {data.next_lesson_id ? <Link className="btn" href={`/lessons/${data.next_lesson_id}`}>Suivante →</Link> : <span />}
      </div>

      {student && (
        <section className="card mt">
          <div className="row between">
            <h2>Demander de l&apos;aide</h2>
            <button className="btn sm" onClick={() => setHelp(help === "lesson" ? null : "lesson")}>{help === "lesson" ? "Fermer" : "Ouvrir le tuteur"}</button>
          </div>
          {help === "lesson" && <TutorChat lessonId={data.id} placeholder="Je ne comprends pas…" />}
        </section>
      )}

      <h2 className="mt">Exercices</h2>
      <ErrorBox message={actErr} />
      {data.exercises.length === 0 && <p className="muted">Pas d&apos;exercice pour cette leçon.</p>}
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
