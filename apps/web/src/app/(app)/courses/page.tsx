"use client";
import Link from "next/link";
import { useState } from "react";
import { Badge, Empty, ErrorBox, Loading, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction, useApi } from "@/lib/hooks";
import type { Course, Level, Subject } from "@/lib/types";

export default function CoursesPage() {
  const { user } = useAuth();
  const meta = useApi<{ levels: Level[] }>("/meta");
  const subjects = useApi<Subject[]>("/subjects");
  const [level, setLevel] = useState(user?.role === "student" ? (user.level ?? "") : "");
  const [subject, setSubject] = useState("");
  const { data, error, loading, reload } = useApi<Course[]>("/courses", { level, subject_id: subject });
  const { run, busy, error: actErr } = useAction();
  const admin = user?.role === "admin";
  const published = useApi<{ lesson_id: number; title: string; chapter: string; subject_name: string; teacher_name: string }[]>(user?.role === "student" ? "/my-lessons" : null);

  return (
    <>
      <PageHead title="Cours" subtitle="Par niveau, matière et chapitre." />
      {published.data && published.data.length > 0 && (
        <section className="card" style={{ marginBottom: "1rem" }}>
          <h2>Publiés par mes enseignants</h2>
          <ul className="list">
            {published.data.map((p) => (
              <li key={p.lesson_id} className="row between">
                <Link href={`/lessons/${p.lesson_id}`}><strong>{p.title}</strong></Link>
                <span className="small muted">{p.subject_name} · {p.chapter} · {p.teacher_name}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      <div className="row" style={{ marginBottom: "1rem" }}>
        <select aria-label="Niveau" value={level} onChange={(e) => setLevel(e.target.value)} style={{ width: "auto" }}>
          <option value="">Tous les niveaux</option>
          {meta.data?.levels.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
        </select>
        <select aria-label="Matière" value={subject} onChange={(e) => setSubject(e.target.value)} style={{ width: "auto" }}>
          <option value="">Toutes les matières</option>
          {subjects.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
      </div>
      <ErrorBox message={error ?? actErr} onRetry={reload} />
      {loading && !data ? <Loading /> : data && data.length === 0 ? <Empty>Aucun cours ne correspond à ces filtres.</Empty> : (
        <div className="grid cols-2">
          {data?.map((c) => (
            <article className="card stack tight" key={c.id}>
              <div className="row">
                <Badge>{c.subject_name}</Badge><Badge>{c.level_label}</Badge>
                {c.validated ? <Badge kind="ok">Validé</Badge> : <Badge kind="warn">À valider</Badge>}
              </div>
              <h2><Link href={`/courses/${c.id}`} style={{ color: "inherit" }}>{c.title}</Link></h2>
              <p className="muted small">{c.description}</p>
              <div className="small muted">{c.lesson_count} leçon(s) · {c.exercise_count} exercice(s)</div>
              {admin && (
                <div className="row">
                  <button className="btn sm" disabled={busy} onClick={() => run(async () => { await api(`/courses/${c.id}`, { method: "PATCH", body: { validated: !c.validated } }); await reload(); })}>
                    {c.validated ? "Retirer la validation" : "Valider ce cours"}
                  </button>
                </div>
              )}
            </article>
          ))}
        </div>
      )}
    </>
  );
}
