"use client";
import Link from "next/link";
import { useState } from "react";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, Notice, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction, useApi } from "@/lib/hooks";
import type { Course, Level, Subject } from "@/lib/types";

export default function TeacherContent() {
  const { user } = useAuth();
  const courses = useApi<Course[]>("/courses");
  const [creating, setCreating] = useState(false);
  const [addLesson, setAddLesson] = useState<Course | null>(null);
  const mine = (courses.data ?? []).filter((c) => c.author_id === user?.id);

  return (
    <>
      <PageHead title="Mes cours" subtitle="Crée des cours, des leçons et des exercices. Un administrateur valide ensuite le contenu." actions={<button className="btn primary" onClick={() => setCreating(true)}>+ Nouveau cours</button>} />
      <ErrorBox message={courses.error} onRetry={courses.reload} />
      {courses.loading && !courses.data ? <Loading /> : mine.length === 0 ? <Empty>Tu n&apos;as pas encore créé de cours.</Empty> : (
        <div className="grid cols-2">
          {mine.map((c) => (
            <article className="card stack tight" key={c.id}>
              <div className="row"><Badge>{c.subject_name}</Badge><Badge>{c.level_label}</Badge>{c.validated ? <Badge kind="ok">Validé</Badge> : <Badge kind="warn">En attente de validation</Badge>}</div>
              <h2 style={{ margin: 0 }}><Link href={`/courses/${c.id}`} style={{ color: "inherit" }}>{c.title}</Link></h2>
              <p className="small muted">{c.lesson_count} leçon(s) · {c.exercise_count} exercice(s) · version {c.version}</p>
              <div><button className="btn sm" onClick={() => setAddLesson(c)}>+ Leçon</button></div>
            </article>
          ))}
        </div>
      )}
      {creating && <NewCourse onClose={() => setCreating(false)} onCreated={() => { setCreating(false); courses.reload(); }} />}
      {addLesson && <NewLesson course={addLesson} onClose={() => setAddLesson(null)} onCreated={() => { setAddLesson(null); courses.reload(); }} />}
    </>
  );
}

function NewCourse({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const { user } = useAuth();
  const subjects = useApi<Subject[]>("/subjects");
  const meta = useApi<{ levels: Level[] }>("/meta");
  // Un enseignant crée des cours dans sa seule matière.
  const [f, setF] = useState({ subject_id: String(user?.subject_id ?? ""), level: "3e", title: "", description: "" });
  const { run, busy, error } = useAction();
  return (
    <Modal title="Nouveau cours" onClose={onClose}>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); run(async () => { await api("/courses", { body: { ...f, subject_id: Number(f.subject_id) } }); onCreated(); }); }}>
        <ErrorBox message={error} />
        <div className="form-grid">
          <Field label="Matière">{(id) => <input id={id} readOnly disabled value={subjects.data?.find((s) => String(s.id) === f.subject_id)?.name ?? "—"} />}</Field>
          <Field label="Niveau">{(id) => <select id={id} value={f.level} onChange={(e) => setF({ ...f, level: e.target.value })}>{meta.data?.levels.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}</select>}</Field>
        </div>
        <Field label="Titre">{(id) => <input id={id} required minLength={3} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}</Field>
        <Field label="Description">{(id) => <textarea id={id} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />}</Field>
        <button className="btn primary" disabled={busy}>Créer le cours</button>
      </form>
    </Modal>
  );
}

interface ExDraft { question: string; choices: string[]; correct_index: number; explanation: string; hint: string; difficulty: number }
const blankEx = (): ExDraft => ({ question: "", choices: ["", ""], correct_index: 0, explanation: "", hint: "", difficulty: 1 });

function NewLesson({ course, onClose, onCreated }: { course: Course; onClose: () => void; onCreated: () => void }) {
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [exs, setExs] = useState<ExDraft[]>([]);
  const { run, busy, error, setError } = useAction();
  const patch = (i: number, p: Partial<ExDraft>) => setExs(exs.map((e, j) => (j === i ? { ...e, ...p } : e)));

  return (
    <Modal title={`Nouvelle leçon — ${course.title}`} onClose={onClose}>
      <form className="stack" onSubmit={(e) => {
        e.preventDefault();
        const invalid = exs.findIndex((x) => x.choices.filter((c) => c.trim()).length < 2 || !x.choices[x.correct_index]?.trim());
        if (invalid >= 0) {
          setError(`Exercice ${invalid + 1} : remplis au moins deux choix, dont la bonne réponse cochée.`);
          return;
        }
        run(async () => {
          const { id } = await api<{ id: number }>(`/courses/${course.id}/lessons`, { body: { title, content, position: course.lesson_count + 1 } });
          for (const x of exs) {
            // On retire les choix vides en recalculant l'index de la bonne réponse (sinon il se décale).
            const kept = x.choices.map((c, k) => ({ c: c.trim(), k })).filter((o) => o.c);
            const correct = kept.findIndex((o) => o.k === x.correct_index);
            await api(`/lessons/${id}/exercises`, { body: { question: x.question, choices: kept.map((o) => o.c), correct_index: correct, explanation: x.explanation, hints: x.hint ? [x.hint] : [], difficulty: x.difficulty } });
          }
          onCreated();
        });
      }}>
        <ErrorBox message={error} />
        <Field label="Titre de la leçon">{(id) => <input id={id} required minLength={2} value={title} onChange={(e) => setTitle(e.target.value)} />}</Field>
        <Field label="Contenu" hint="Sépare les paragraphes par une ligne vide.">{(id) => <textarea id={id} required rows={8} value={content} onChange={(e) => setContent(e.target.value)} />}</Field>
        {exs.map((x, i) => (
          <fieldset key={i} className="stack" style={{ border: "1px solid var(--line)", borderRadius: 12 }}>
            <legend>Exercice {i + 1}</legend>
            <Field label="Question">{(id) => <textarea id={id} required value={x.question} onChange={(e) => patch(i, { question: e.target.value })} style={{ minHeight: 60 }} />}</Field>
            {x.choices.map((c, k) => (
              <div className="row" key={k} style={{ flexWrap: "nowrap" }}>
                <input type="radio" name={`ok-${i}`} checked={x.correct_index === k} onChange={() => patch(i, { correct_index: k })} aria-label={`Choix ${k + 1} correct`} />
                <input aria-label={`Choix ${k + 1}`} placeholder={`Choix ${k + 1}`} value={c} onChange={(e) => patch(i, { choices: x.choices.map((v, j) => (j === k ? e.target.value : v)) })} />
              </div>
            ))}
            {x.choices.length < 6 && <button type="button" className="btn sm" onClick={() => patch(i, { choices: [...x.choices, ""] })}>+ Choix</button>}
            <Field label="Explication de la correction">{(id) => <input id={id} value={x.explanation} onChange={(e) => patch(i, { explanation: e.target.value })} />}</Field>
            <Field label="Indice">{(id) => <input id={id} value={x.hint} onChange={(e) => patch(i, { hint: e.target.value })} />}</Field>
            <button type="button" className="btn sm danger" onClick={() => setExs(exs.filter((_, j) => j !== i))}>Retirer cet exercice</button>
          </fieldset>
        ))}
        <button type="button" className="btn" onClick={() => setExs([...exs, blankEx()])}>+ Ajouter un exercice</button>
        <Notice>La bonne réponse est celle dont le bouton radio est coché.</Notice>
        <button className="btn primary" disabled={busy}>Enregistrer la leçon</button>
      </form>
    </Modal>
  );
}
