"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Badge, ErrorBox, Loading, PageHead, Progress } from "@/components/ui";
import { useApi } from "@/lib/hooks";

export default function AttemptReview() {
  const { id } = useParams<{ id: string }>();
  const { data, error, loading, reload } = useApi<any>(`/mock-attempts/${id}`);
  if (loading) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return null;
  const ratio = data.max_score ? data.score / data.max_score : 0;
  return (
    <>
      <PageHead title={data.title} subtitle="Correction" actions={data.overtime ? <Badge kind="warn">Rendu hors délai</Badge> : undefined} />
      <div className="card stack">
        <div className="stat">{data.score}/{data.max_score}</div>
        <Progress value={ratio} warn={ratio < 0.5} />
      </div>
      {data.to_review.length > 0 && (
        <section className="card mt soft">
          <h2>Notions à revoir</h2>
          <ul>{data.to_review.map((l: any) => <li key={l.lesson_id}><Link href={`/lessons/${l.lesson_id}`}>{l.lesson_title}</Link> — {l.errors} erreur(s)</li>)}</ul>
        </section>
      )}
      <div className="stack mt">
        {data.questions.map((q: any, n: number) => (
          <section className="card stack tight" key={q.exercise_id}>
            <div className="row between"><strong>Question {n + 1}</strong>{q.is_correct ? <Badge kind="ok">Juste</Badge> : <Badge kind="bad">{q.chosen_index === null ? "Sans réponse" : "Faux"}</Badge>}</div>
            <p style={{ margin: 0 }}>{q.question}</p>
            {q.choices.map((c: string, i: number) => (
              <div key={i} className={`choice ${i === q.correct_index ? "right" : i === q.chosen_index ? "wrong" : ""}`}><strong>{String.fromCharCode(65 + i)}.</strong> <span>{c}</span></div>
            ))}
            {q.explanation && <p className="small muted">{q.explanation}</p>}
          </section>
        ))}
      </div>
      <p className="mt"><Link href="/mock-exams">← Examens blancs</Link></p>
    </>
  );
}
