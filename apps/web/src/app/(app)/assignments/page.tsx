"use client";
import Link from "next/link";
import { useState } from "react";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, PageHead, Progress } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useChild } from "@/lib/child";
import { countdown, fmtDateTime } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { Assignment, Course, SchoolClass, Subject } from "@/lib/types";

export default function AssignmentsPage() {
  const { user } = useAuth();
  const { studentId, childId } = useChild();
  const [past, setPast] = useState(false);
  const [creating, setCreating] = useState(false);
  const blocked = user?.role === "parent" && !childId;
  const { data, error, loading, reload } = useApi<Assignment[]>(blocked ? null : "/assignments", { student_id: studentId, include_past: past });
  if (!user) return null;
  const teacher = user.role === "teacher";

  return (
    <>
      <PageHead
        title="Devoirs"
        subtitle={teacher ? "Chaque devoir génère automatiquement un parcours de préparation pour les élèves de la classe." : "Les devoirs de la classe et leur parcours de préparation."}
        actions={teacher && <button className="btn primary" onClick={() => setCreating(true)}>+ Nouveau devoir</button>}
      />
      <label className="checkbox" style={{ marginBottom: "1rem" }}><input type="checkbox" checked={past} onChange={(e) => setPast(e.target.checked)} /> Afficher les devoirs passés</label>
      {blocked && <Empty action={<Link className="btn primary" href="/family">Ajouter un enfant</Link>}>Associe d&apos;abord un enfant.</Empty>}
      <ErrorBox message={error} onRetry={reload} />
      {loading && !data ? <Loading /> : data && data.length === 0 ? <Empty>Aucun devoir {past ? "" : "à venir"} pour l&apos;instant.</Empty> : (
        <div className="stack">
          {data?.map((a) => (
            <article className="card" key={a.id}>
              <div className="row between">
                <h2 style={{ margin: 0 }}><Link href={`/assignments/${a.id}`} style={{ color: "inherit" }}>{a.title}</Link></h2>
                <div className="row"><Badge>{a.subject_name}</Badge><Badge>{a.kind}</Badge>{a.mandatory_prep && <Badge kind="warn">Préparation obligatoire</Badge>}</div>
              </div>
              <p className="small muted">{a.class_name} · à rendre le {fmtDateTime(a.due_at)} ({countdown(a.due_at)}) · {a.estimated_minutes} min</p>
              {a.prep_total > 0 && (
                <>
                  <div className="small">Préparation : {a.prep_done}/{a.prep_total} étapes</div>
                  <Progress value={a.prep_done / a.prep_total} />
                </>
              )}
            </article>
          ))}
        </div>
      )}
      {creating && <CreateAssignment onClose={() => setCreating(false)} onCreated={() => { setCreating(false); reload(); }} />}
    </>
  );
}

function CreateAssignment({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const classes = useApi<SchoolClass[]>("/classes");
  const subjects = useApi<Subject[]>("/subjects");
  const [f, setF] = useState({ class_id: "", course_id: "", title: "", description: "", kind: "devoir", day: "", time: "10:00", estimated_minutes: "60", mandatory_prep: false, success_criteria: "" });
  const klass = classes.data?.find((c) => String(c.id) === f.class_id);
  // Un enseignant par matière : le devoir est dans la matière de l'enseignant pour cette classe.
  const subjectId = klass?.my_subject_id ?? undefined;
  const subjectName = subjects.data?.find((s) => s.id === subjectId)?.name;
  const courses = useApi<Course[]>(klass && subjectId ? "/courses" : null, { level: klass?.level, subject_id: subjectId });
  const { run, busy, error } = useAction();
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });

  return (
    <Modal title="Nouveau devoir" onClose={onClose}>
      <form className="stack" onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          await api("/assignments", { body: { class_id: Number(f.class_id), course_id: f.course_id ? Number(f.course_id) : null, title: f.title, description: f.description, kind: f.kind, due_at: `${f.day}T${f.time}:00`, estimated_minutes: Number(f.estimated_minutes), mandatory_prep: f.mandatory_prep, success_criteria: f.success_criteria } });
          onCreated();
        });
      }}>
        <ErrorBox message={error} />
        <div className="form-grid">
          <Field label="Classe">{(id) => <select id={id} required value={f.class_id} onChange={(e) => setF({ ...f, class_id: e.target.value, course_id: "" })}><option value="">Choisir…</option>{classes.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>}</Field>
          <Field label="Matière">{(id) => <input id={id} value={subjectName ?? (klass ? "—" : "Choisis d'abord la classe")} readOnly disabled />}</Field>
        </div>
        <Field label="Cours concerné (facultatif)" hint="Les étapes de révision pointeront vers ce cours.">{(id) => <select id={id} value={f.course_id} onChange={set("course_id")}><option value="">—</option>{courses.data?.map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}</select>}</Field>
        <Field label="Titre">{(id) => <input id={id} required minLength={3} value={f.title} onChange={set("title")} />}</Field>
        <Field label="Description">{(id) => <textarea id={id} value={f.description} onChange={set("description")} />}</Field>
        <div className="form-grid">
          <Field label="Type">{(id) => <select id={id} value={f.kind} onChange={set("kind")}><option value="devoir">Devoir</option><option value="interrogation">Interrogation</option><option value="composition">Composition</option></select>}</Field>
          <Field label="Date limite">{(id) => <input id={id} type="date" required value={f.day} onChange={set("day")} />}</Field>
          <Field label="Heure">{(id) => <input id={id} type="time" required value={f.time} onChange={set("time")} />}</Field>
          <Field label="Durée estimée (min)">{(id) => <input id={id} type="number" min={5} max={600} value={f.estimated_minutes} onChange={set("estimated_minutes")} />}</Field>
        </div>
        <Field label="Critères de réussite">{(id) => <textarea id={id} value={f.success_criteria} onChange={set("success_criteria")} />}</Field>
        <label className="checkbox"><input type="checkbox" checked={f.mandatory_prep} onChange={(e) => setF({ ...f, mandatory_prep: e.target.checked })} /> Préparation obligatoire (suivie, sans bloquer l&apos;accès aux cours)</label>
        <button className="btn primary" disabled={busy}>Créer le devoir</button>
      </form>
    </Modal>
  );
}
