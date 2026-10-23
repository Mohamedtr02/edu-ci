"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { Badge, ErrorBox, Field, Loading, Notice, PageHead, Progress } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useChild } from "@/lib/child";
import { countdown, fmtDate, fmtDateTime } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";

export default function AssignmentDetail() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const { studentId } = useChild();
  const { data, error, loading, reload } = useApi<any>(`/assignments/${id}`, { student_id: studentId });
  const { run, busy, error: actErr } = useAction();
  const [editing, setEditing] = useState(false);
  const [due, setDue] = useState({ day: "", time: "10:00" });
  const [mandatory, setMandatory] = useState<boolean | null>(null);
  const [saved, setSaved] = useState(false);

  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data || !user) return null;
  const teacher = user.role === "teacher" || user.role === "admin";

  return (
    <>
      <PageHead title={data.title} subtitle={`${data.subject_name} · ${data.class_name}`} actions={<><Badge>{data.kind}</Badge>{data.mandatory_prep && <Badge kind="warn">Préparation obligatoire</Badge>}</>} />
      <div className="card stack">
        <p><strong>À rendre le {fmtDateTime(data.due_at)}</strong> ({countdown(data.due_at)}) · durée estimée {data.estimated_minutes} min</p>
        {data.description && <p>{data.description}</p>}
        {data.success_criteria && <div><h3>Critères de réussite</h3><p>{data.success_criteria}</p></div>}
        {data.course_id && <p><Link className="btn sm" href={`/courses/${data.course_id}`}>Voir le cours associé</Link></p>}
      </div>

      {saved && <div className="mt"><Notice kind="success">Devoir modifié. Les parcours de préparation ont été recalculés (les étapes déjà réalisées sont conservées) et les élèves ont été prévenus.</Notice></div>}
      <ErrorBox message={actErr} />

      {!teacher && (
        <section className="card mt">
          <h2>Parcours de préparation</h2>
          {data.preparations?.length === 0 ? <p className="muted">Aucune étape générée.</p> : (
            <ol className="list" style={{ paddingLeft: 0 }}>
              {data.preparations?.map((p: any) => (
                <li key={p.id} className="row between">
                  <div className="grow">
                    <strong>{p.title}</strong> {p.mandatory && <Badge kind="warn">Obligatoire</Badge>} {p.overdue && <Badge kind="bad">En retard</Badge>}
                    <div className="small muted">{fmtDate(p.scheduled_date)} · {p.minutes} min</div>
                    <div className="small">{p.description}</div>
                  </div>
                  {p.status === "done" ? <Badge kind="ok">Fait</Badge> : user.role === "student" && (
                    <button className="btn sm" disabled={busy} onClick={() => run(async () => { await api(`/preparations/${p.id}/complete`, { method: "POST" }); await reload(); })}>Marquer fait</button>
                  )}
                </li>
              ))}
            </ol>
          )}
        </section>
      )}

      {teacher && (
        <>
          <section className="card mt">
            <div className="row between">
              <h2>Élèves ({data.students.length})</h2>
              <button className="btn sm" onClick={() => setEditing(!editing)}>{editing ? "Annuler" : "Modifier le devoir"}</button>
            </div>
            <div className="table-wrap">
              <table>
                <thead><tr><th>Élève</th><th>Préparation</th><th style={{ width: "35%" }} /></tr></thead>
                <tbody>
                  {data.students.map((s: any) => (
                    <tr key={s.id}><td>{s.full_name}</td><td>{s.prep_done}/{s.prep_total}</td><td>{s.prep_total > 0 && <Progress value={s.prep_done / s.prep_total} />}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          {editing && (
            <section className="card mt stack">
              <h2>Modifier</h2>
              <div className="form-grid">
                <Field label="Nouvelle date limite">{(i) => <input id={i} type="date" value={due.day} onChange={(e) => setDue({ ...due, day: e.target.value })} />}</Field>
                <Field label="Heure">{(i) => <input id={i} type="time" value={due.time} onChange={(e) => setDue({ ...due, time: e.target.value })} />}</Field>
              </div>
              <label className="checkbox"><input type="checkbox" checked={mandatory ?? data.mandatory_prep} onChange={(e) => setMandatory(e.target.checked)} /> Préparation obligatoire</label>
              <div>
                <button className="btn primary" disabled={busy} onClick={() => run(async () => {
                  const body: Record<string, unknown> = {};
                  if (due.day) body.due_at = `${due.day}T${due.time}:00`;
                  if (mandatory !== null) body.mandatory_prep = mandatory;
                  await api(`/assignments/${id}`, { method: "PATCH", body });
                  setEditing(false); setSaved(true); await reload();
                })}>Enregistrer</button>
              </div>
            </section>
          )}
        </>
      )}

      {data.changes?.length > 0 && (
        <section className="card mt">
          <h2>Historique des modifications</h2>
          <ul className="list small">{data.changes.map((c: any, i: number) => <li key={i}>{fmtDateTime(c.created_at)} — {c.summary}</li>)}</ul>
        </section>
      )}
      <p className="mt"><Link href="/assignments">← Tous les devoirs</Link></p>
    </>
  );
}
