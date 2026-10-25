"use client";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import LatexText from "@/components/LatexText";
import QuestionInput, { isAnswered, type Answer, type Kind } from "@/components/QuestionInput";
import { Badge, ErrorBox, Loading, Notice, PageHead, Progress } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate, pct } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";

export default function MockExamPage() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const { data, error, loading, reload } = useApi<any>(`/mock-exams/${id}`);
  const [attempt, setAttempt] = useState<{ attempt_id: number; deadline: string } | null>(null);
  const { run, busy, error: actErr } = useAction();
  if (loading) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data || !user) return null;

  if (attempt) return <Taking exam={data} attempt={attempt} />;
  const student = user.role === "student";
  return (
    <>
      <PageHead title={data.title} subtitle={`${data.subject_name} · ${data.question_count} questions · ${data.duration_minutes} min`} />
      <ErrorBox message={actErr} />
      {student ? (
        <div className="card stack">
          <p>Le chronomètre démarre dès que tu commences. Tu peux rendre ta copie à tout moment ; une copie rendue après la fin du temps est signalée comme « hors délai ».</p>
          <div><button className="btn primary" disabled={busy} onClick={() => run(async () => setAttempt(await api("/mock-exams/" + id + "/attempts", { method: "POST" })))}>Commencer l&apos;examen</button></div>
        </div>
      ) : (
        <>
          <Results examId={id} />
          <section className="card mt">
            <h2>Sujet</h2>
            <ol>{data.questions.map((q: any) => <li key={q.exercise_id} style={{ marginBottom: 8 }}><LatexText text={q.question} /><div className="small muted">Bonne réponse : <LatexText text={expected(q)} /></div></li>)}</ol>
          </section>
        </>
      )}
      <p className="mt"><Link href="/mock-exams">← Tous les examens blancs</Link></p>
    </>
  );
}

/** Bonne réponse en clair, quel que soit le type de question (vue enseignant et correction). */
function expected(q: any): string {
  if (q.correct_indexes) return q.correct_indexes.map((i: number) => q.choices[i]).join(" ; ");
  if (q.value !== undefined) return `${q.value}${q.unit ? ` ${q.unit}` : ""}${q.tolerance && Number(q.tolerance) ? ` (± ${q.tolerance})` : ""}`;
  if (q.accepted) return q.accepted.join(" ; ");
  if (q.correct_index !== undefined && q.correct_index !== null) return q.kind === "vrai_faux" ? ["Vrai", "Faux"][q.correct_index] : q.choices[q.correct_index];
  return "";
}

function Results({ examId }: { examId: string }) {
  const { data, error, loading } = useApi<any>(`/mock-exams/${examId}/results`);
  if (loading) return <Loading />;
  if (error) return <ErrorBox message={error} />;
  if (!data) return null;
  return (
    <div className="grid cols-2">
      <section className="card">
        <h2>Résultats</h2>
        {data.students.length === 0 ? <p className="muted">Aucune copie rendue.</p> : (
          <table><thead><tr><th>Élève</th><th>Note</th><th /></tr></thead><tbody>
            {data.students.map((s: any) => <tr key={s.student_id}><td>{s.full_name}</td><td>{s.score}/{s.max_score}</td><td>{s.overtime && <Badge kind="warn">Hors délai</Badge>} <Link href={`/mock-attempts/${s.attempt_id}`}>Copie</Link></td></tr>)}
          </tbody></table>
        )}
        {data.not_taken.length > 0 && <p className="small muted mt">Pas encore passé : {data.not_taken.map((s: any) => s.full_name).join(", ")}</p>}
      </section>
      <section className="card">
        <h2>Questions difficiles</h2>
        <ul className="list small">
          {data.per_question.map((q: any) => <li key={q.exercise_id}><div>{q.question}</div><div className="muted">{q.lesson_title} · réussite {pct(q.success_rate)}</div></li>)}
        </ul>
      </section>
    </div>
  );
}

function Taking({ exam, attempt }: { exam: any; attempt: { attempt_id: number; deadline: string } }) {
  const router = useRouter();
  // Réponses conservées pendant l'onglet : un rechargement de page ne fait pas perdre la copie.
  const storeKey = `edu_ci_exam_${attempt.attempt_id}`;
  const [answers, setAnswersState] = useState<Record<string, Answer>>(() => {
    try {
      return JSON.parse(window.sessionStorage.getItem(storeKey) ?? "{}");
    } catch {
      return {};
    }
  });
  const setAnswers = (next: Record<string, Answer>) => {
    setAnswersState(next);
    try {
      window.sessionStorage.setItem(storeKey, JSON.stringify(next));
    } catch {
      /* stockage indisponible : on continue sans */
    }
  };
  const [left, setLeft] = useState(() => Math.max(0, Math.floor((Date.parse(attempt.deadline + "Z") - Date.now()) / 1000)));
  const { run, busy, error } = useAction();
  const submitted = useRef(false);

  const submit = (auto = false) =>
    run(async () => {
      if (submitted.current) return;
      submitted.current = true;
      try {
        await api(`/mock-attempts/${attempt.attempt_id}/submit`, { body: { answers } });
        try {
          window.sessionStorage.removeItem(storeKey);
        } catch {
          /* rien à nettoyer */
        }
        router.replace(`/mock-attempts/${attempt.attempt_id}`);
      } catch (e) {
        submitted.current = false;
        throw e;
      }
    });

  useEffect(() => {
    const t = setInterval(() => setLeft((s) => Math.max(0, s - 1)), 1000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    if (left === 0 && !submitted.current) submit(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [left]);

  const mm = String(Math.floor(left / 60)).padStart(2, "0");
  const ss = String(left % 60).padStart(2, "0");
  const answered = exam.questions.filter((q: any) => isAnswered((q.kind ?? "qcm") as Kind, answers[q.exercise_id])).length;

  return (
    <>
      <div className="card row between" style={{ position: "sticky", top: 8, zIndex: 5 }}>
        <strong>{exam.title}</strong>
        <div className="row"><span className="stat" style={{ fontSize: "1.4rem", color: left < 120 ? "var(--danger)" : undefined }} role="timer" aria-label="Temps restant">{mm}:{ss}</span><span className="small muted">{answered}/{exam.questions.length} réponses</span></div>
      </div>
      <Progress value={answered / exam.questions.length} />
      <ErrorBox message={error} />
      {left === 0 && <Notice>Temps écoulé : ta copie est en cours d&apos;envoi.</Notice>}
      <div className="stack mt">
        {exam.questions.map((q: any, n: number) => (
          <section className="card stack" key={q.exercise_id}>
            <div className="row between"><strong>Question {n + 1}</strong>{q.points > 1 && <span className="small muted">{q.points} points</span>}</div>
            <div><LatexText text={q.question} /></div>
            <QuestionInput
              kind={(q.kind ?? "qcm") as Kind}
              choices={q.choices}
              unit={q.unit}
              value={answers[q.exercise_id]}
              label={`Réponse à la question ${n + 1}`}
              onChange={(v) => setAnswers({ ...answers, [q.exercise_id]: v })}
            />
          </section>
        ))}
      </div>
      <div className="mt row">
        <button className="btn primary" disabled={busy} onClick={() => { if (answered === exam.questions.length || window.confirm(`Il te reste ${exam.questions.length - answered} question(s) sans réponse. Rendre quand même ?`)) submit(); }}>Rendre ma copie</button>
      </div>
    </>
  );
}
