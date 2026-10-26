"use client";
import Link from "next/link";
import { Empty, ErrorBox, Loading, PageHead, Progress as Bar } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { useChild } from "@/lib/child";
import { fmtDate, pct } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { Progress } from "@/lib/types";

export default function ProgressPage() {
  const { user } = useAuth();
  const { studentId, childId } = useChild();
  const blocked = user?.role === "parent" && !childId;
  const { data, error, loading, reload } = useApi<Progress>(blocked ? null : "/progress", { student_id: studentId });
  if (blocked) return <Empty action={<Link className="btn primary" href="/family">Ajouter un enfant</Link>}>Associe d&apos;abord un enfant.</Empty>;
  if (user && user.role !== "student" && user.role !== "parent") return <Empty>La progression individuelle est visible par l&apos;élève et ses parents. Les enseignants consultent les résultats par classe.</Empty>;
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return null;
  return (
    <>
      <PageHead title={user?.role === "parent" ? `Résultats de ${data.student.full_name}` : "Ma progression"} subtitle="Ces indicateurs servent à accompagner, pas à juger." />
      <div className="grid cols-2">
        <section className="card">
          <h2>Par matière</h2>
          {data.subjects.length === 0 ? <p className="muted">Pas encore de cours pour ce niveau.</p> : (
            <ul className="list">
              {data.subjects.map((s) => (
                <li key={s.subject_id}>
                  <div className="row between"><strong>{s.name}</strong><span className="small">{pct(s.success_rate)} de réussite</span></div>
                  <Bar value={s.success_rate ?? 0} warn={(s.success_rate ?? 1) < 0.5} />
                  <span className="small muted">{s.attempted}/{s.total_exercises} exercices travaillés</span>
                </li>
              ))}
            </ul>
          )}
        </section>
        <section className="card">
          <h2>Notions à revoir</h2>
          {data.weak_lessons.length === 0 ? <p className="muted">Aucune difficulté repérée pour l&apos;instant.</p> : (
            <ul className="list">
              {data.weak_lessons.map((w) => (
                <li key={w.lesson_id}>{user?.role === "student" ? <Link href={`/lessons/${w.lesson_id}`}>{w.lesson_title}</Link> : w.lesson_title}<div className="small muted">{w.course_title} · {w.errors} erreur(s)</div></li>
              ))}
            </ul>
          )}
        </section>
        <section className="card">
          <h2>Régularité</h2>
          <p>Cette semaine : <strong>{data.sessions.week_done}</strong> séance(s) terminée(s) sur {data.sessions.week_planned}. {data.sessions.late > 0 && <span style={{ color: "var(--danger)" }}>{data.sessions.late} en retard.</span>}</p>
          <p>Préparations : {data.preparations.done} faites, {data.preparations.pending} à faire, {data.preparations.overdue} en retard.</p>
        </section>
        <section className="card">
          <h2>Derniers examens blancs</h2>
          {data.mock_exams.length === 0 ? <p className="muted">Aucun examen blanc passé.</p> : (
            <ul className="list">
              {data.mock_exams.map((m) => <li key={m.attempt_id} className="row between"><Link href={`/mock-attempts/${m.attempt_id}`}>{m.title}</Link><span>{m.score}/{m.max_score} <span className="muted small">· {fmtDate(m.date)}</span></span></li>)}
            </ul>
          )}
        </section>
        {(data.self_checks?.length ?? 0) > 0 && (
          <section className="card">
            <h2>Auto-évaluations des démonstrations</h2>
            <p className="small muted" style={{ marginTop: 0 }}>Critères que l&apos;élève pense avoir atteints après avoir comparé sa rédaction avec la réponse attendue (pas une note).</p>
            <ul className="list">
              {data.self_checks!.map((c, k) => (
                <li key={k} className="row between">
                  <span><Link href={`/lessons/${c.lesson_id}`}>{c.lesson_title}</Link>{c.label ? ` — ${c.label})` : ""} <span className="muted small">{c.statement}</span></span>
                  <span>{c.checked}/{c.total} <span className="muted small">· {fmtDate(c.date)}</span></span>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </>
  );
}
