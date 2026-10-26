"use client";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { Fragment, useEffect, useRef, useState } from "react";
import { ExerciseHeader, SubquestionText, startsExercise } from "@/components/ExerciseContext";
import EvaluationSettingsFields, { STATE_LABELS, settingsBody, settingsFrom, type EvalSettings } from "@/components/EvaluationSettings";
import LatexText from "@/components/LatexText";
import QuestionInput, { isAnswered, type Answer, type Kind } from "@/components/QuestionInput";
import { Badge, ErrorBox, Loading, Notice, PageHead, Progress } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime, pct } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";

const RESULTS_TEXT: Record<string, string> = {
  immediate: "Ta note s'affiche dès que tu rends ta copie.",
  after_close: "Ta note sera visible après la fermeture.",
  manual: "Ta note sera visible quand ton professeur la publiera.",
};

export default function MockExamPage() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const { data, error, loading, reload, setData } = useApi<any>(`/mock-exams/${id}`);
  const [attempt, setAttempt] = useState<{ attempt_id: number; deadline: string } | null>(null);
  const { run, busy, error: actErr } = useAction();
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data || !user) return null;

  if (attempt) return <Taking exam={data} attempt={attempt} />;
  const student = user.role === "student";
  const st = STATE_LABELS[data.state] ?? { label: data.state };
  const period = [data.opens_at && `ouverture ${fmtDateTime(data.opens_at)}`, data.closes_at && `fermeture ${fmtDateTime(data.closes_at)}`].filter(Boolean).join(" · ");
  return (
    <>
      <PageHead
        title={data.title}
        subtitle={`${data.kind_label} · ${data.subject_name} · ${data.question_count} questions · ${data.max_score} points · ${data.duration_minutes} min`}
        actions={<Badge kind={st.kind}>{st.label}</Badge>}
      />
      {period && <p className="small muted" style={{ marginTop: 0 }}>{period}</p>}
      <ErrorBox message={actErr} />
      {student ? (
        <div className="card stack">
          {data.state === "a_venir" && <Notice>Cette évaluation ouvre le {fmtDateTime(data.opens_at)}. Le sujet sera visible à ce moment-là.</Notice>}
          {data.state === "ferme" && <Notice>Cette évaluation est fermée.</Notice>}
          {data.state === "ouvert" && (
            <>
              <p>
                Le chronomètre démarre dès que tu commences{data.closes_at ? ` (et s'arrête au plus tard à la fermeture, le ${fmtDateTime(data.closes_at)})` : ""}.
                Une copie rendue après la fin du temps est signalée « hors délai ».
              </p>
              <p className="small muted" style={{ margin: 0 }}>
                {data.attempts_left === null ? "Tentatives illimitées." : `Tentative(s) restante(s) : ${data.attempts_left}.`} {RESULTS_TEXT[data.results_visibility]}
                {data.hints_allowed ? " Les indices sont autorisés." : " Pas d'indice pendant l'évaluation."}
              </p>
              <div>
                <button className="btn primary" disabled={busy || data.attempts_left === 0} onClick={() => run(async () => setAttempt(await api(`/mock-exams/${id}/attempts`, { method: "POST" })))}>
                  {data.attempts_left === 0 ? "Plus de tentative" : "Commencer"}
                </button>
              </div>
            </>
          )}
        </div>
      ) : (
        <TeacherView exam={data} onChange={setData} />
      )}
      <p className="mt"><Link href="/mock-exams">← Toutes les évaluations</Link></p>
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

type PdfBuild = { id: number; status: "pending" | "ready" | "error"; errors: { message: string }[] };

/** Sujet à distribuer et corrigé, compilés en PDF par le service LaTeX (quelques secondes à deux minutes). */
function PrintCard({ examId }: { examId: number }) {
  const [builds, setBuilds] = useState<Record<string, PdfBuild>>({});
  const { run, busy, error } = useAction();
  const pending = Object.entries(builds).filter(([, b]) => b.status === "pending");
  useEffect(() => {
    if (!pending.length) return;
    const t = setInterval(() => {
      for (const [variant, b] of pending) api<PdfBuild>(`/builds/${b.id}`).then((nb) => setBuilds((all) => ({ ...all, [variant]: nb }))).catch(() => {});
    }, 3000);
    return () => clearInterval(t);
  }, [pending.map(([v, b]) => `${v}${b.id}${b.status}`).join()]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="card flat stack tight">
      <strong>Version papier</strong>
      <ErrorBox message={error} />
      <div className="row">
        {(["sujet", "corrige"] as const).map((variant) => {
          const b = builds[variant];
          const label = variant === "sujet" ? "Sujet" : "Corrigé";
          return b?.status === "ready" ? (
            <a key={variant} className="btn sm primary" href={`/api/v1/builds/${b.id}/pdf`} target="_blank" rel="noreferrer">Ouvrir le {label.toLowerCase()} (PDF)</a>
          ) : (
            <button key={variant} className="btn sm" disabled={busy || b?.status === "pending"} onClick={() => run(async () => {
              const nb = await api<PdfBuild>(`/mock-exams/${examId}/pdf?variant=${variant}`, { method: "POST" });
              setBuilds((all) => ({ ...all, [variant]: nb }));
            })}>{b?.status === "pending" ? `${label} : préparation…` : `${label} en PDF`}</button>
          );
        })}
      </div>
      {Object.values(builds).filter((b) => b.status === "error").map((b) => <div key={b.id} className="alert small">{b.errors.map((e) => e.message).join(" ")}</div>)}
      <span className="small muted">Les questions sont celles figées à la création de l&apos;évaluation. Le corrigé est réservé à l&apos;enseignant.</span>
    </div>
  );
}

function TeacherView({ exam, onChange }: { exam: any; onChange: (e: any) => void }) {
  const results = useApi<any>(`/mock-exams/${exam.id}/results`);
  const [settings, setSettings] = useState<EvalSettings>(settingsFrom(exam));
  const [points, setPoints] = useState<Record<string, string>>(Object.fromEntries(exam.questions.map((q: any) => [String(q.exercise_id), String(q.points)])));
  const [notice, setNotice] = useState<string | null>(null);
  const { run, busy, error } = useAction();
  const submitted = (results.data?.students?.length ?? 0) > 0;
  const editable = exam.class_id !== null;
  const fmtDuration = (s: number | null) => (s === null || s === undefined ? "—" : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`);

  return (
    <div className="stack">
      <ErrorBox message={error} />
      {notice && <Notice kind="success">{notice}</Notice>}
      {editable && <PrintCard examId={exam.id} />}
      {exam.results_visibility === "manual" && (
        <div className="alert info row between">
          <span>{exam.results_released ? "Notes publiées : les élèves et leurs parents les voient." : "Notes non publiées : les élèves ne voient pas encore leur note."}</span>
          {!exam.results_released && <button className="btn sm primary" disabled={busy} onClick={() => run(async () => { const r = await api<{ notified: number }>(`/mock-exams/${exam.id}/release`, { method: "POST" }); onChange({ ...exam, results_released: true }); setNotice(`Notes publiées : ${r.notified} élève(s) prévenu(s), ainsi que leurs parents.`); })}>Publier les notes</button>}
        </div>
      )}

      {results.loading ? <Loading /> : results.data && (
        <div className="grid cols-2">
          <section className="card">
            <div className="row between"><h2 style={{ margin: 0 }}>Résultats</h2>{results.data.average !== null && <span>Moyenne : <strong>{pct(results.data.average)}</strong></span>}</div>
            {results.data.students.length === 0 ? <p className="muted">Aucune copie rendue.</p> : (
              <div className="table-wrap"><table><thead><tr><th>Élève</th><th>Note</th><th>Tentatives</th><th>Durée</th><th /></tr></thead><tbody>
                {results.data.students.map((s: any) => (
                  <tr key={s.student_id}>
                    <td>{s.full_name}</td><td>{s.score}/{s.max_score}</td><td>{s.attempts}</td><td>{fmtDuration(s.duration_seconds)}</td>
                    <td>{s.overtime && <Badge kind="warn">Hors délai</Badge>} <Link href={`/mock-attempts/${s.attempt_id}`}>Copie</Link></td>
                  </tr>
                ))}
              </tbody></table></div>
            )}
            {results.data.not_taken.length > 0 && <p className="small muted mt">Pas encore passé : {results.data.not_taken.map((s: any) => s.full_name).join(", ")}</p>}
          </section>
          <section className="card">
            <h2>Questions difficiles</h2>
            <ul className="list small">
              {results.data.per_question.map((q: any) => <li key={q.exercise_id}><div><LatexText text={q.question} /></div><div className="muted">{q.lesson_title} · {q.points} pt · réussite {pct(q.success_rate)}</div></li>)}
            </ul>
          </section>
        </div>
      )}

      {editable && (
        <section className="card stack">
          <h2 style={{ margin: 0 }}>Paramètres</h2>
          <EvaluationSettingsFields value={settings} onChange={setSettings} showKind={false} />
          <div><button className="btn primary" disabled={busy} onClick={() => run(async () => { onChange(await api(`/mock-exams/${exam.id}`, { method: "PATCH", body: settingsBody(settings, false) })); setNotice("Paramètres enregistrés."); })}>Enregistrer les paramètres</button></div>
        </section>
      )}

      <section className="card stack">
        <div className="row between">
          <h2 style={{ margin: 0 }}>Sujet et barème</h2>
          <span className="small muted">Questions figées : modifier une leçon ne change pas cette évaluation.</span>
        </div>
        <ol className="stack" style={{ paddingLeft: "1.2rem", margin: 0 }}>
          {exam.questions.map((q: any) => (
            <li key={q.exercise_id}>
              <div className="row between" style={{ alignItems: "flex-start" }}>
                <div className="grow"><LatexText text={q.question} /><div className="small muted">Bonne réponse : <LatexText text={expected(q)} /></div></div>
                <label className="small row" style={{ flexWrap: "nowrap" }}>
                  <input type="number" min={0.5} max={100} step={0.5} disabled={!editable || submitted} value={points[String(q.exercise_id)] ?? ""} onChange={(e) => setPoints({ ...points, [String(q.exercise_id)]: e.target.value })} style={{ width: 80 }} aria-label="Points" /> pt
                </label>
              </div>
            </li>
          ))}
        </ol>
        {editable && (submitted ? <p className="small muted">Des copies ont été rendues : le barème est verrouillé.</p> : (
          <div><button className="btn" disabled={busy} onClick={() => run(async () => {
            const body = Object.fromEntries(Object.entries(points).map(([k, v]) => [k, Number(v.replace(",", "."))]));
            onChange(await api(`/mock-exams/${exam.id}/points`, { method: "PUT", body: { points: body } }));
            setNotice("Barème enregistré.");
          })}>Enregistrer le barème</button></div>
        ))}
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
          <Fragment key={q.exercise_id}>
          {startsExercise(exam.questions, n) && <ExerciseHeader ctx={q.context} />}
          <section className="card stack">
            <div className="row between"><strong>Question {n + 1}</strong>{q.points > 1 && <span className="small muted">{q.points} points</span>}</div>
            {q.context && <SubquestionText ctx={q.context} />}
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
          </Fragment>
        ))}
      </div>
      <div className="mt row">
        <button className="btn primary" disabled={busy} onClick={() => { if (answered === exam.questions.length || window.confirm(`Il te reste ${exam.questions.length - answered} question(s) sans réponse. Rendre quand même ?`)) submit(); }}>Rendre ma copie</button>
      </div>
    </>
  );
}
