"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Fragment } from "react";
import { ExerciseHeader, SubquestionText, startsExercise } from "@/components/ExerciseContext";
import LatexText from "@/components/LatexText";
import QuestionInput, { type Kind } from "@/components/QuestionInput";
import { Badge, ErrorBox, Loading, PageHead, Progress } from "@/components/ui";
import { useApi } from "@/lib/hooks";

export default function AttemptReview() {
  const { id } = useParams<{ id: string }>();
  const { data, error, loading, reload } = useApi<any>(`/mock-attempts/${id}`);
  if (loading) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return null;
  const ratio = data.max_score && data.score !== null ? data.score / data.max_score : 0;
  const waiting = data.results_visibility === "manual" ? "quand ton professeur publiera les notes" : `après la fermeture${data.closes_at ? ` (${new Date(data.closes_at + "Z").toLocaleString("fr-FR", { timeZone: "UTC" })})` : ""}`;
  return (
    <>
      <PageHead title={data.title} subtitle="Correction" actions={data.overtime ? <Badge kind="warn">Rendu hors délai</Badge> : undefined} />
      {data.results_visible ? (
        <div className="card stack">
          <div className="stat">{data.score}/{data.max_score}</div>
          <Progress value={ratio} warn={ratio < 0.5} />
          {!data.corrections_visible && <span className="small muted">La correction détaillée n&apos;est pas affichée pour cette évaluation.</span>}
        </div>
      ) : (
        <div className="alert info">Copie bien rendue. Ta note et la correction seront visibles {waiting}.</div>
      )}
      {data.to_review.length > 0 && (
        <section className="card mt soft">
          <h2>Notions à revoir</h2>
          <ul>{data.to_review.map((l: any) => <li key={l.lesson_id}><Link href={`/lessons/${l.lesson_id}`}>{l.lesson_title}</Link> — {l.errors} erreur(s)</li>)}</ul>
        </section>
      )}
      <div className="stack mt">
        {data.questions.map((q: any, n: number) => (
          <Fragment key={q.exercise_id}>
          {startsExercise(data.questions, n) && <ExerciseHeader ctx={q.context} />}
          <section className="card stack tight">
            <div className="row between">
              <strong>Question {n + 1}</strong>
              {!data.corrections_visible ? <span className="small muted">{q.points} pt</span>
                : q.is_correct ? <Badge kind="ok">Juste</Badge> : q.score > 0 ? <Badge kind="warn">Partiel ({Math.round(q.score * 100)} %)</Badge> : <Badge kind="bad">{q.response === null || q.response === undefined ? "Sans réponse" : "Faux"}</Badge>}
            </div>
            {q.context && <SubquestionText ctx={q.context} />}
            <div><LatexText text={q.question} /></div>
            <QuestionInput
              kind={(q.kind ?? "qcm") as Kind}
              choices={q.choices}
              unit={q.unit}
              value={q.response ?? undefined}
              label={`Ta réponse à la question ${n + 1}`}
              disabled
              correct={!data.corrections_visible || q.kind === "numerique" || q.kind === "courte" ? undefined : { index: q.correct_index ?? null, indexes: q.correct_indexes, order: q.correct_order }}
              onChange={() => {}}
            />
            {data.corrections_visible && (q.kind === "numerique" || q.kind === "courte") && !q.is_correct && (
              <span className="small">Réponse attendue : {q.value !== undefined ? `${q.value}${q.unit ? ` ${q.unit}` : ""}` : (q.accepted ?? []).join(" ; ")}</span>
            )}
            {q.explanation && <p className="small muted"><LatexText text={q.explanation} /></p>}
          </section>
          </Fragment>
        ))}
      </div>
      <p className="mt"><Link href="/mock-exams">← Évaluations</Link></p>
    </>
  );
}
