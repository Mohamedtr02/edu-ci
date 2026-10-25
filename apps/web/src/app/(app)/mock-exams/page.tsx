"use client";
import Link from "next/link";
import { useState } from "react";
import EvaluationSettingsFields, { STATE_LABELS, defaultSettings, settingsBody } from "@/components/EvaluationSettings";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { Course, SchoolClass, Subject } from "@/lib/types";

export default function MockExamsPage() {
  const { user } = useAuth();
  const { data, error, loading, reload } = useApi<any[]>("/mock-exams");
  const [creating, setCreating] = useState(false);
  if (!user) return null;
  const canCreate = user.role === "student" || user.role === "teacher";
  return (
    <>
      <PageHead
        title="Évaluations"
        subtitle="Interrogations, devoirs, examens blancs, évaluations de chapitre et entraînements : corrigés automatiquement."
        actions={canCreate && <button className="btn primary" onClick={() => setCreating(true)}>{user.role === "teacher" ? "+ Créer une évaluation" : "+ M'entraîner"}</button>}
      />
      <ErrorBox message={error} onRetry={reload} />
      {loading && !data ? <Loading /> : data && data.length === 0 ? <Empty>Aucune évaluation pour l&apos;instant.</Empty> : (
        <div className="grid cols-2">
          {data?.map((e) => (
            <article className="card stack tight" key={e.id}>
              <div className="row">
                <Badge>{e.kind_label}</Badge><Badge>{e.subject_name}</Badge><Badge>{e.duration_minutes} min</Badge>
                {e.by_teacher && <Badge kind={STATE_LABELS[e.state]?.kind}>{STATE_LABELS[e.state]?.label ?? e.state}</Badge>}
              </div>
              <h2 style={{ margin: 0 }}><Link href={`/mock-exams/${e.id}`} style={{ color: "inherit" }}>{e.title}</Link></h2>
              <p className="small muted" style={{ margin: 0 }}>
                {e.question_count} questions · {e.max_score} points
                {e.closes_at && ` · à rendre avant le ${fmtDateTime(e.closes_at)}`}
                {e.state === "a_venir" && e.opens_at && ` · ouvre le ${fmtDateTime(e.opens_at)}`}
              </p>
              {user.role === "student" && e.attempts_left !== null && e.attempts_left !== undefined && <span className="small muted">Tentative(s) restante(s) : {e.attempts_left}</span>}
              {user.role === "student" && e.last_result && (
                e.last_result.visible
                  ? <p style={{ margin: 0 }}>Dernier résultat : <strong>{e.last_result.score}/{e.last_result.max_score}</strong> · <Link href={`/mock-attempts/${e.last_result.attempt_id}`}>Revoir</Link></p>
                  : <p className="small muted" style={{ margin: 0 }}>Copie rendue · note pas encore disponible</p>
              )}
            </article>
          ))}
        </div>
      )}
      {creating && <CreateExam teacher={user.role === "teacher"} onClose={() => setCreating(false)} onCreated={() => { setCreating(false); reload(); }} />}
    </>
  );
}

function CreateExam({ teacher, onClose, onCreated }: { teacher: boolean; onClose: () => void; onCreated: () => void }) {
  const { user } = useAuth();
  const subjects = useApi<Subject[]>("/subjects");
  const classes = useApi<SchoolClass[]>(teacher ? "/classes" : null);
  const [f, setF] = useState({ subject_id: "", class_id: "", title: "", duration_minutes: "30", n_questions: "10", difficulty: "", points: "1" });
  const [settings, setSettings] = useState(defaultSettings());
  const klass = classes.data?.find((c) => String(c.id) === f.class_id);
  const level = teacher ? klass?.level : user?.level ?? undefined;
  // Enseignant : examen dans sa matière uniquement (celle qu'il enseigne dans la classe choisie).
  const subjectId = teacher ? (klass?.my_subject_id ? String(klass.my_subject_id) : "") : f.subject_id;
  const [courseIds, setCourseIds] = useState<number[]>([]);
  const courses = useApi<Course[]>(subjectId && level ? "/courses" : null, { level, subject_id: subjectId });
  const { run, busy, error } = useAction();
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });

  return (
    <Modal title={teacher ? "Créer une évaluation" : "Créer un entraînement"} onClose={onClose}>
      <form className="stack" onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          await api("/mock-exams", { body: {
            subject_id: Number(subjectId), class_id: teacher ? Number(f.class_id) : undefined, title: f.title || undefined,
            duration_minutes: Number(f.duration_minutes), n_questions: Number(f.n_questions), difficulty: f.difficulty ? Number(f.difficulty) : undefined,
            course_ids: courseIds.length ? courseIds : undefined, points: Number(f.points.replace(",", ".")) || 1,
            ...(teacher ? settingsBody(settings) : { kind: "entrainement" }),
          } });
          onCreated();
        });
      }}>
        <ErrorBox message={error} />
        {teacher && <Field label="Classe">{(id) => <select id={id} required value={f.class_id} onChange={set("class_id")}><option value="">Choisir…</option>{classes.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>}</Field>}
        {teacher ? (
          <Field label="Matière">{(id) => <input id={id} readOnly disabled value={subjects.data?.find((s) => String(s.id) === subjectId)?.name ?? "Choisis d'abord la classe"} />}</Field>
        ) : (
          <Field label="Matière">{(id) => <select id={id} required value={f.subject_id} onChange={set("subject_id")}><option value="">Choisir…</option>{subjects.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>}</Field>
        )}
        {courses.data && courses.data.length > 0 && (
          <fieldset style={{ border: "1px solid var(--line)", borderRadius: 10 }}>
            <legend className="small">Chapitres (tous si aucun coché)</legend>
            {courses.data.map((c) => (
              <label className="checkbox" key={c.id}><input type="checkbox" checked={courseIds.includes(c.id)} onChange={(e) => setCourseIds(e.target.checked ? [...courseIds, c.id] : courseIds.filter((x) => x !== c.id))} /> {c.title}</label>
            ))}
          </fieldset>
        )}
        <Field label="Titre (facultatif)">{(id) => <input id={id} value={f.title} onChange={set("title")} />}</Field>
        <div className="form-grid">
          <Field label="Durée (min)">{(id) => <input id={id} type="number" min={5} max={240} value={f.duration_minutes} onChange={set("duration_minutes")} />}</Field>
          <Field label="Nombre de questions">{(id) => <input id={id} type="number" min={1} max={40} value={f.n_questions} onChange={set("n_questions")} />}</Field>
          <Field label="Difficulté">{(id) => <select id={id} value={f.difficulty} onChange={set("difficulty")}><option value="">Toutes</option><option value="1">Facile</option><option value="2">Moyenne</option><option value="3">Difficile</option></select>}</Field>
          {teacher && <Field label="Points par question" hint="Modifiable question par question ensuite">{(id) => <input id={id} inputMode="decimal" value={f.points} onChange={set("points")} />}</Field>}
        </div>
        {teacher && <EvaluationSettingsFields value={settings} onChange={setSettings} />}
        <button className="btn primary" disabled={busy || !subjectId}>Générer le sujet</button>
      </form>
    </Modal>
  );
}
