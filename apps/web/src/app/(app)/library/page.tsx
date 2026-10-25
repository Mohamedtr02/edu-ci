"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, Notice, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction, useApi } from "@/lib/hooks";
import type { Level, SchoolClass, Subject } from "@/lib/types";

interface LessonRow {
  id: number; title: string; status: string; library: boolean; mine: boolean; editable: boolean; origin_lesson_id: number | null;
  has_version: boolean; latex: boolean; publications: { id: number; class_id: number; class_name: string; version_id: number }[];
}
interface Chapter {
  id: number; title: string; description: string; subject_id: number; subject_name: string; level: string; level_label: string;
  series: string[]; library: boolean; mine: boolean; lessons: LessonRow[];
}

export default function LibraryPage() {
  const { user } = useAuth();
  const router = useRouter();
  const meta = useApi<{ levels: (Level & { series: string[] })[]; subjects: Subject[] }>("/meta");
  const [f, setF] = useState({ subject_id: "", level: "", serie: "" });
  const subjectId = user?.role === "teacher" ? String(user.subject_id ?? "") : f.subject_id;
  const lib = useApi<{ chapters: Chapter[]; compiler: boolean }>(user && (user.role === "teacher" || user.role === "admin") ? "/library" : null, { subject_id: subjectId, level: f.level, serie: f.serie });
  const [newChapter, setNewChapter] = useState(false);
  const [newLesson, setNewLesson] = useState<Chapter | null>(null);
  const [publish, setPublish] = useState<{ lesson: LessonRow; chapter: Chapter } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const { run, busy, error } = useAction();
  if (!user) return null;
  if (user.role !== "teacher" && user.role !== "admin") return <Empty>Page réservée aux enseignants et aux administrateurs.</Empty>;
  const admin = user.role === "admin";
  const series = meta.data?.levels.find((l) => l.code === f.level)?.series ?? [];

  return (
    <>
      <PageHead
        title="Bibliothèque des cours"
        subtitle={admin ? "Rédige les leçons en LaTeX, valide-les : elles deviennent la référence d'Edu-CI pour les élèves et les enseignants." : "Publie les leçons d'Edu-CI à tes classes, telles quelles ou après les avoir copiées et adaptées."}
        actions={<button className="btn primary" onClick={() => setNewChapter(true)}>+ Nouveau chapitre</button>}
      />
      <div className="row" style={{ marginBottom: "1rem" }}>
        {admin && (
          <select aria-label="Matière" value={f.subject_id} onChange={(e) => setF({ ...f, subject_id: e.target.value })} style={{ width: "auto" }}>
            <option value="">Toutes les matières</option>
            {meta.data?.subjects.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        )}
        <select aria-label="Niveau" value={f.level} onChange={(e) => setF({ ...f, level: e.target.value, serie: "" })} style={{ width: "auto" }}>
          <option value="">Tous les niveaux</option>
          {meta.data?.levels.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
        </select>
        {series.length > 0 && (
          <select aria-label="Série" value={f.serie} onChange={(e) => setF({ ...f, serie: e.target.value })} style={{ width: "auto" }}>
            <option value="">Toutes les séries</option>
            {series.map((s) => <option key={s}>{s}</option>)}
          </select>
        )}
      </div>
      <ErrorBox message={lib.error ?? error} onRetry={lib.reload} />
      {notice && <Notice kind="success">{notice}</Notice>}
      {lib.data && !lib.data.compiler && <Notice>Compilation PDF non configurée sur ce serveur : l&apos;éditeur, l&apos;aperçu et la publication fonctionnent, mais pas le bouton « Compiler le PDF ».</Notice>}
      {lib.loading && !lib.data ? <Loading /> : lib.data && lib.data.chapters.length === 0 ? <Empty>Aucun chapitre pour ces critères.</Empty> : (
        <div className="stack">
          {lib.data?.chapters.map((c) => (
            <section className="card" key={c.id}>
              <div className="row between">
                <div>
                  <h2 style={{ margin: 0 }}>{c.title}</h2>
                  <div className="small muted">
                    {c.subject_name} · {c.level_label}{c.series.length ? ` (${c.series.join(", ")})` : ""} · {c.library ? "Bibliothèque Edu-CI" : "Chapitre personnel"}
                  </div>
                </div>
                <div className="row">
                  {(admin || c.mine || c.subject_id === user.subject_id) && <button className="btn sm" onClick={() => setNewLesson(c)}>+ Leçon</button>}
                  {admin && <button className="btn sm danger" disabled={busy} onClick={() => run(async () => { if (await removeChapter(c)) setNotice(`Chapitre « ${c.title} » supprimé.`); await lib.reload(); })}>Supprimer le chapitre</button>}
                </div>
              </div>
              {c.lessons.filter((l) => l.status !== "archived").length === 0 ? <p className="muted small">Aucune leçon.</p> : (
                <ul className="list">
                  {c.lessons.filter((l) => l.status !== "archived").map((l) => (
                    <li key={l.id} className="row between">
                      <div>
                        <strong>{l.title}</strong>{" "}
                        {l.library ? <Badge kind="ok">Edu-CI</Badge> : <Badge>{l.origin_lesson_id ? "Ma copie" : "Ma leçon"}</Badge>}{" "}
                        {l.status === "draft" && <Badge kind="warn">Brouillon</Badge>}
                        {!l.latex && <Badge>Texte (ancien format)</Badge>}
                        {l.publications.length > 0 && <div className="small muted">Publiée : {l.publications.map((p) => p.class_name).join(", ")}</div>}
                      </div>
                      <div className="row">
                        {(l.status === "validated" || l.publications.length > 0) && <Link className="btn sm" href={`/lessons/${l.id}`}>Voir</Link>}
                        {l.editable && <Link className="btn sm primary" href={`/editor/${l.id}`}>Modifier</Link>}
                        {!admin && l.library && l.status === "validated" && c.subject_id === user.subject_id && (
                          <button className="btn sm" disabled={busy} onClick={() => run(async () => { const r = await api<{ id: number }>(`/lessons/${l.id}/copy`, { method: "POST" }); router.push(`/editor/${r.id}`); })}>Copier et modifier</button>
                        )}
                        {!admin && c.subject_id === user.subject_id && ((l.library && l.latex && l.status === "validated") || l.mine) && (
                          <button className="btn sm accent" onClick={() => setPublish({ lesson: l, chapter: c })}>Publier</button>
                        )}
                        {l.editable && <button className="btn sm" disabled={busy} onClick={() => window.confirm(`Archiver « ${l.title} » ? Elle ne sera plus proposée (les publications existantes et les résultats des élèves restent). Tu pourras la restaurer.`) && run(async () => { await api(`/lessons/${l.id}/archive`, { method: "POST" }); await lib.reload(); })}>Archiver</button>}
                        {admin && <button className="btn sm danger" disabled={busy} onClick={() => run(async () => { if (await removeLesson(l)) setNotice(`« ${l.title} » supprimée.`); await lib.reload(); })}>Supprimer</button>}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
              {c.lessons.some((l) => l.status === "archived") && (
                <details className="mt">
                  <summary className="small muted">Leçons archivées ({c.lessons.filter((l) => l.status === "archived").length})</summary>
                  <ul className="list">
                    {c.lessons.filter((l) => l.status === "archived").map((l) => (
                      <li key={l.id} className="row between">
                        <span className="muted">{l.title} <Badge>Archivée</Badge></span>
                        <div className="row">
                          <button className="btn sm" disabled={busy} onClick={() => run(async () => { await api(`/lessons/${l.id}/restore`, { method: "POST" }); setNotice(`« ${l.title} » restaurée.`); await lib.reload(); })}>Restaurer</button>
                          {admin && <button className="btn sm danger" disabled={busy} onClick={() => run(async () => { if (await removeLesson(l)) setNotice(`« ${l.title} » supprimée.`); await lib.reload(); })}>Supprimer</button>}
                        </div>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </section>
          ))}
        </div>
      )}
      {newChapter && meta.data && <ChapterModal levels={meta.data.levels} subjects={meta.data.subjects} fixedSubject={admin ? null : user.subject_id} onClose={() => setNewChapter(false)} onDone={() => { setNewChapter(false); lib.reload(); }} />}
      {newLesson && <LessonModal chapter={newLesson} onClose={() => setNewLesson(null)} onDone={(id) => router.push(`/editor/${id}`)} />}
      {publish && <PublishModal lesson={publish.lesson} chapter={publish.chapter} onClose={() => setPublish(null)} onDone={(m) => { setPublish(null); setNotice(m); lib.reload(); }} />}
    </>
  );
}

type Usage = { deletable: boolean; blocking: string[]; versions: number; exercises: number; files: number; copies: number };

/** Suppression définitive (administrateur) : refusée si la leçon a déjà servi aux élèves, qui peut alors être archivée. */
async function removeLesson(l: LessonRow): Promise<boolean> {
  const u = await api<Usage>(`/lessons/${l.id}/usage`);
  if (!u.deletable) {
    const why = `« ${l.title} » ne peut pas être supprimée : ${u.blocking.join(", ")}.`;
    if (l.status === "archived") {
      window.alert(`${why}\n\nElle reste archivée : invisible pour les élèves, résultats conservés.`);
    } else if (window.confirm(`${why}\n\nL'archiver à la place ? Elle disparaît de la bibliothèque et des recherches ; les résultats des élèves sont conservés.`)) {
      await api(`/lessons/${l.id}/archive`, { method: "POST" });
    }
    return false;
  }
  const details = [`${u.versions} version(s)`, `${u.exercises} exercice(s)`, `${u.files} fichier(s)`].join(", ");
  const copies = u.copies ? `\nLes ${u.copies} copie(s) faites par des enseignants sont conservées.` : "";
  if (!window.confirm(`Supprimer définitivement « ${l.title} » ?\n\nSeront effacés : ${details}.${copies}\n\nCette action est irréversible.`)) return false;
  await api(`/lessons/${l.id}`, { method: "DELETE" });
  return true;
}

async function removeChapter(c: Chapter): Promise<boolean> {
  const u = await api<{ lessons: number; deletable: boolean; blocked: { title: string; blocking: string[] }[] }>(`/chapters/${c.id}/usage`);
  if (!u.deletable) {
    window.alert(`Le chapitre « ${c.title} » ne peut pas être supprimé : ${u.blocked.map((b) => `« ${b.title} » (${b.blocking.join(", ")})`).join(" ; ")}.\n\nLes résultats des élèves et le travail des enseignants sont conservés. Tu peux archiver les leçons concernées pour les retirer des élèves.`);
    return false;
  }
  if (!window.confirm(`Supprimer définitivement le chapitre « ${c.title} »${u.lessons ? ` et ses ${u.lessons} leçon(s)` : ""} ?\n\nCette action est irréversible.`)) return false;
  await api(`/chapters/${c.id}`, { method: "DELETE" });
  return true;
}

function ChapterModal({ levels, subjects, fixedSubject, onClose, onDone }: { levels: (Level & { series: string[] })[]; subjects: Subject[]; fixedSubject: number | null; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ subject_id: String(fixedSubject ?? ""), level: "3e", title: "", series: [] as string[] });
  const { run, busy, error } = useAction();
  const series = levels.find((l) => l.code === f.level)?.series ?? [];
  return (
    <Modal title="Nouveau chapitre" onClose={onClose}>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); run(async () => { await api("/chapters", { body: { subject_id: Number(f.subject_id), level: f.level, series: f.series.length ? f.series : null, title: f.title } }); onDone(); }); }}>
        <ErrorBox message={error} />
        <div className="form-grid">
          <Field label="Matière">{(id) => <select id={id} required disabled={fixedSubject !== null} value={f.subject_id} onChange={(e) => setF({ ...f, subject_id: e.target.value })}><option value="">Choisir…</option>{subjects.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>}</Field>
          <Field label="Niveau">{(id) => <select id={id} value={f.level} onChange={(e) => setF({ ...f, level: e.target.value, series: [] })}>{levels.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}</select>}</Field>
        </div>
        {series.length > 0 && (
          <fieldset style={{ border: "1px solid var(--line)", borderRadius: 10 }}>
            <legend className="small">Séries concernées (toutes si aucune cochée)</legend>
            <div className="row">{series.map((s) => <label key={s} className="checkbox"><input type="checkbox" checked={f.series.includes(s)} onChange={(e) => setF({ ...f, series: e.target.checked ? [...f.series, s] : f.series.filter((x) => x !== s) })} /> {s}</label>)}</div>
          </fieldset>
        )}
        <Field label="Titre du chapitre">{(id) => <input id={id} required minLength={2} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="Calcul littéral" />}</Field>
        <button className="btn primary" disabled={busy}>Créer</button>
      </form>
    </Modal>
  );
}

function LessonModal({ chapter, onClose, onDone }: { chapter: Chapter; onClose: () => void; onDone: (id: number) => void }) {
  const [title, setTitle] = useState("");
  const { run, busy, error } = useAction();
  return (
    <Modal title={`Nouvelle leçon — ${chapter.title}`} onClose={onClose}>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); run(async () => { const r = await api<{ id: number }>(`/chapters/${chapter.id}/lessons`, { body: { title } }); onDone(r.id); }); }}>
        <ErrorBox message={error} />
        <Field label="Titre de la leçon" hint="Un modèle LaTeX prêt à remplir s'ouvre ensuite dans l'éditeur.">{(id) => <input id={id} required minLength={2} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Équations du premier degré" />}</Field>
        <button className="btn primary" disabled={busy}>Créer et ouvrir l&apos;éditeur</button>
      </form>
    </Modal>
  );
}

function PublishModal({ lesson, chapter, onClose, onDone }: { lesson: LessonRow; chapter: Chapter; onClose: () => void; onDone: (msg: string) => void }) {
  const classes = useApi<SchoolClass[]>("/classes");
  const mine = (classes.data ?? []).filter((c) => c.my_subject_id === chapter.subject_id);
  const [classId, setClassId] = useState("");
  const { run, busy, error } = useAction();
  return (
    <Modal title={`Publier « ${lesson.title} »`} onClose={onClose}>
      <div className="stack">
        <p className="small muted">{lesson.library ? "La leçon est publiée telle que validée par Edu-CI." : "Ta leçon est figée dans une nouvelle version au moment de la publication."}</p>
        <ErrorBox message={error} />
        {classes.loading ? <Loading /> : mine.length === 0 ? <Empty>Aucune de tes classes dans cette matière.</Empty> : (
          <Field label="Classe">{(fid) => <select id={fid} value={classId} onChange={(e) => setClassId(e.target.value)}><option value="">Choisir…</option>{mine.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.level_label}){lesson.publications.some((p) => p.class_id === c.id) ? " — déjà publiée" : ""}</option>)}</select>}</Field>
        )}
        <button className="btn primary" disabled={busy || !classId} onClick={() => run(async () => {
          const r = await api<{ version_number: number }>(`/classes/${classId}/publications`, { body: { lesson_id: lesson.id } });
          onDone(`« ${lesson.title} » publiée (version ${r.version_number}).`);
        })}>Publier</button>
      </div>
    </Modal>
  );
}
