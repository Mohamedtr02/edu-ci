"use client";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import ClassSelfAssessments from "@/components/SelfAssessments";
import { Badge, ErrorBox, Loading, PageHead, Progress } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { pct } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { SchoolClass } from "@/lib/types";

export default function ClassDetail() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const router = useRouter();
  const { data, error, loading, reload } = useApi<any>(`/classes/${id}/results`);
  const { run, busy, error: actErr } = useAction();
  if (loading) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data || !user) return null;
  const c: SchoolClass = data.class;
  const manager = user.role === "admin" || c.owner_id === user.id;
  return (
    <>
      <PageHead
        title={c.name}
        subtitle={`${c.level_label} · ${c.member_count} élève(s)${data.subject ? ` · résultats en ${data.subject.name}` : ""}`}
        actions={c.owner_id === user.id ? <Badge kind="ok">Professeur principal</Badge> : undefined}
      />
      <div className="card stack tight">
        <p style={{ margin: 0 }}>Code élèves : <code style={{ fontSize: "1.3rem", fontWeight: 800 }}>{c.join_code}</code> — à communiquer à tes élèves.</p>
        <p style={{ margin: 0 }}>Code enseignants : <code style={{ fontSize: "1.3rem", fontWeight: 800 }}>{c.teacher_code}</code> — pour les collègues des autres matières.</p>
      </div>
      <ErrorBox message={actErr} />
      <section className="card mt">
        <h2>Équipe pédagogique</h2>
        <p className="small muted">Un enseignant par matière.</p>
        <ul className="list">
          {c.teachers.map((t) => (
            <li key={t.teacher_id} className="row between">
              <span><strong>{t.subject_name}</strong> — {t.full_name}{t.teacher_id === c.owner_id && " (professeur principal)"}</span>
              {t.teacher_id !== c.owner_id && (manager || t.teacher_id === user.id) && (
                <button
                  className="btn sm danger"
                  disabled={busy}
                  onClick={() =>
                    window.confirm(t.teacher_id === user.id ? "Quitter cette classe ?" : `Retirer ${t.full_name} de la classe ?`) &&
                    run(async () => {
                      await api(`/classes/${id}/teachers/${t.teacher_id}`, { method: "DELETE" });
                      if (t.teacher_id === user.id) router.replace("/classes");
                      else await reload();
                    })
                  }
                >
                  {t.teacher_id === user.id ? "Quitter la classe" : "Retirer"}
                </button>
              )}
            </li>
          ))}
        </ul>
      </section>
      <div className="grid cols-2 mt" style={{ alignItems: "start" }}>
        <section className="card" style={{ gridColumn: "1 / -1" }}>
          <h2>Résultats individuels{data.subject && ` — ${data.subject.name}`}</h2>
          {data.students.length === 0 ? <p className="muted">Aucun élève pour l&apos;instant.</p> : (
            <div className="table-wrap"><table>
              <thead><tr><th>Élève</th><th>Exercices</th><th>Réussite</th><th>Préparations</th><th>Moy. examens blancs</th>{manager && <th />}</tr></thead>
              <tbody>
                {data.students.map((s: any) => (
                  <tr key={s.id}>
                    <td>{s.full_name}</td><td>{s.exercises_attempted}</td><td>{pct(s.success_rate)}</td>
                    <td style={{ minWidth: 120 }}>{s.preps_done}/{s.preps_total}{s.preps_total > 0 && <Progress value={s.preps_done / s.preps_total} />}</td>
                    <td>{pct(s.mock_exam_average)}</td>
                    {manager && <td><button className="btn sm danger" disabled={busy} onClick={() => window.confirm(`Retirer ${s.full_name} de la classe ?`) && run(async () => { await api(`/classes/${id}/members/${s.id}`, { method: "DELETE" }); await reload(); })}>Retirer</button></td>}
                  </tr>
                ))}
              </tbody>
            </table></div>
          )}
        </section>
        <section className="card" style={{ gridColumn: "1 / -1" }}>
          <h2>Notions difficiles pour la classe</h2>
          {data.hard_lessons.length === 0 ? <p className="muted">Pas encore assez de données.</p> : (
            <ul className="list">{data.hard_lessons.map((l: any) => <li key={l.lesson_id} className="row between"><Link href={`/lessons/${l.lesson_id}`}>{l.lesson_title}</Link><span className="muted small">{l.students_in_difficulty} élève(s) en difficulté</span></li>)}</ul>
          )}
        </section>
        <ClassSelfAssessments classId={id} />
      </div>
      <p className="mt"><Link href="/classes">← Mes classes</Link></p>
    </>
  );
}
