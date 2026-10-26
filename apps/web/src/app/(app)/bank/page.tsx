"use client";
import Link from "next/link";
import { useState } from "react";
import EvaluationSettingsFields, { defaultSettings, settingsBody } from "@/components/EvaluationSettings";
import LatexText from "@/components/LatexText";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, Notice, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction, useApi } from "@/lib/hooks";
import type { Level, SchoolClass, Subject } from "@/lib/types";

interface BankItem {
  id: number; uid: string | null; group_uid: string | null; kind: string; kind_label: string; question: string; choices: string[]; unit: string; difficulty: number;
  explanation: string; solution: Record<string, any>; hints: string[]; hints_status: string;
  hint_drafts: { text: string; flag: string | null }[] | null; hints_model: string | null;
  lesson: { id: number; title: string; library: boolean }; chapter: { id: number; title: string };
  subject_name: string; level: string; level_label: string; editable: boolean;
}

const HINT_STATUS: Record<string, { label: string; kind?: "ok" | "warn" | "bad" }> = {
  none: { label: "Pas d'indice" },
  latex: { label: "Indices écrits", kind: "ok" },
  validated: { label: "Indices validés", kind: "ok" },
  draft: { label: "Indices à relire", kind: "warn" },
  to_review: { label: "Indices à revoir (énoncé modifié)", kind: "bad" },
};
const KINDS = [["qcm", "QCM"], ["qcm_multi", "QCM à plusieurs réponses"], ["vrai_faux", "Vrai ou faux"], ["numerique", "Réponse numérique"], ["courte", "Réponse courte"]];

function answerText(e: BankItem): string {
  const s = e.solution;
  if (e.kind === "ordre") return e.choices.join(" → "); // étapes rangées dans le bon ordre (vue enseignant)
  if (s.correct_indexes) return s.correct_indexes.map((i: number) => e.choices[i]).join(" ; ") + (s.scoring === "partiel" ? " (notation partielle)" : "");
  if (s.value !== undefined) return `${s.value}${s.unit ? ` ${s.unit}` : ""}${Number(s.tolerance) ? ` (± ${s.tolerance})` : ""}`;
  if (s.accepted) return s.accepted.join(" ; ");
  if (s.correct_index !== undefined && s.correct_index !== null) return e.choices[s.correct_index] ?? "";
  return "";
}

export default function BankPage() {
  const { user } = useAuth();
  const meta = useApi<{ levels: Level[]; subjects: Subject[] }>("/meta");
  const [f, setF] = useState({ subject_id: "", level: "", kind: "", difficulty: "", hints_status: "", q: "" });
  const bank = useApi<BankItem[]>(user && user.role !== "student" && user.role !== "parent" ? "/bank/exercises" : null, f);
  const [selected, setSelected] = useState<number[]>([]);
  const [review, setReview] = useState<BankItem | null>(null);
  const [examModal, setExamModal] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const { run, busy, error } = useAction();
  if (!user) return null;
  if (user.role !== "teacher" && user.role !== "admin") return <Empty>Page réservée aux enseignants et aux administrateurs.</Empty>;
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const items = bank.data ?? [];
  const toggle = (id: number) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  const editableSelected = items.filter((e) => selected.includes(e.id) && e.editable).map((e) => e.id);

  return (
    <>
      <PageHead
        title="Banque d'exercices"
        subtitle="Les questions des leçons LaTeX, corrigées automatiquement. Les indices sont générés une fois par l'IA, relus, puis servis aux élèves sans aucun coût."
      />
      <div className="row" style={{ marginBottom: "0.8rem" }}>
        <input aria-label="Rechercher" placeholder="Rechercher dans les énoncés" value={f.q} onChange={set("q")} style={{ maxWidth: 220 }} />
        {user.role === "admin" && (
          <select aria-label="Matière" value={f.subject_id} onChange={set("subject_id")} style={{ width: "auto" }}>
            <option value="">Toutes les matières</option>
            {meta.data?.subjects.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        )}
        <select aria-label="Niveau" value={f.level} onChange={set("level")} style={{ width: "auto" }}>
          <option value="">Tous les niveaux</option>
          {meta.data?.levels.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
        </select>
        <select aria-label="Type" value={f.kind} onChange={set("kind")} style={{ width: "auto" }}>
          <option value="">Tous les types</option>
          {KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <select aria-label="Difficulté" value={f.difficulty} onChange={set("difficulty")} style={{ width: "auto" }}>
          <option value="">Toutes difficultés</option>
          {[1, 2, 3].map((d) => <option key={d} value={d}>{"★".repeat(d)}</option>)}
        </select>
        <select aria-label="Indices" value={f.hints_status} onChange={set("hints_status")} style={{ width: "auto" }}>
          <option value="">Tous les indices</option>
          <option value="missing">Sans indice ou à revoir</option>
          <option value="draft">À relire</option>
          <option value="validated">Validés</option>
          <option value="latex">Écrits dans la leçon</option>
        </select>
      </div>
      <div className="row" style={{ marginBottom: "0.8rem" }}>
        <span className="small muted">{selected.length} sélectionné(s)</span>
        <button className="btn sm" disabled={busy || editableSelected.length === 0} onClick={() => run(async () => {
          const r = await api<{ queued: number; skipped: number }>("/bank/hints/generate", { body: { exercise_ids: editableSelected } });
          setNotice(`${r.queued} exercice(s) en cours de génération d'indices (en arrière-plan), ${r.skipped} ignoré(s) car déjà pourvus. Recharge dans un instant pour les relire.`);
        })}>Générer les indices manquants</button>
        {user.role === "teacher" && <button className="btn sm accent" disabled={selected.length === 0} onClick={() => setExamModal(true)}>Créer une évaluation</button>}
        {selected.length > 0 && <button className="btn sm ghost" onClick={() => setSelected([])}>Tout désélectionner</button>}
        <button className="btn sm ghost" onClick={() => bank.reload()}>Recharger</button>
      </div>
      <ErrorBox message={bank.error ?? error} onRetry={bank.reload} />
      {notice && <Notice kind="success">{notice}</Notice>}
      {bank.loading && !bank.data ? <Loading /> : items.length === 0 ? (
        <Empty>Aucun exercice. Les exercices viennent des questions (<code>qcm</code>, <code>vraifaux</code>, <code>numerique</code>, <code>courte</code>) des leçons LaTeX validées ou publiées.</Empty>
      ) : (
        <div className="stack">
          {items.map((e) => (
            <article key={e.id} className="card stack tight">
              <div className="row between">
                <span className="row" style={{ gap: 6 }}>
                  <label className="checkbox"><input type="checkbox" checked={selected.includes(e.id)} onChange={() => toggle(e.id)} /> <Badge>{e.kind_label}</Badge> <span className="small muted">{"★".repeat(e.difficulty)}</span></label>
                  {e.group_uid && (
                    <button type="button" className="btn sm ghost" title="Sélectionne toutes les questions de cet exercice (énoncé commun et figures repris dans l'évaluation)"
                      onClick={() => setSelected((s) => [...new Set([...s, ...items.filter((x) => x.lesson.id === e.lesson.id && x.group_uid === e.group_uid).map((x) => x.id)])])}>
                      Tout l&apos;exercice <code className="small">{e.group_uid}</code>
                    </button>
                  )}
                </span>
                <span className="small muted">{e.subject_name} · {e.level_label} · {e.chapter.title} › <Link href={`/lessons/${e.lesson.id}`}>{e.lesson.title}</Link>{!e.lesson.library && " (ma leçon)"}</span>
              </div>
              <div><LatexText text={e.question} /></div>
              {e.choices.length > 0 && e.kind !== "vrai_faux" && (
                <ol type="A" className="small" style={{ margin: 0 }}>{e.choices.map((c, i) => <li key={i}><LatexText text={c} /></li>)}</ol>
              )}
              <div className="small"><strong>Réponse :</strong> <LatexText text={answerText(e)} /></div>
              <div className="row between">
                <span><Badge kind={HINT_STATUS[e.hints_status]?.kind}>{HINT_STATUS[e.hints_status]?.label ?? e.hints_status}</Badge>{e.hints_model && <span className="small muted"> · {e.hints_model}</span>}</span>
                <span className="row">
                  {(e.hints.length > 0 || e.hint_drafts) && <button className="btn sm" onClick={() => setReview(e)}>{e.hints_status === "draft" || e.hints_status === "to_review" ? "Relire les indices" : "Voir les indices"}</button>}
                  {e.editable && e.hints_status !== "latex" && (
                    <button className="btn sm" disabled={busy} onClick={() => run(async () => {
                      await api(`/exercises/${e.id}/hints/generate`, { method: "POST" });
                      await bank.reload();
                      setNotice("Indices proposés : relis-les puis valide-les.");
                    })}>{e.hints.length || e.hint_drafts ? "Régénérer" : "Générer les indices"}</button>
                  )}
                </span>
              </div>
            </article>
          ))}
        </div>
      )}
      {review && <ReviewModal item={review} onClose={() => setReview(null)} onDone={(m) => { setReview(null); setNotice(m); bank.reload(); }} />}
      {examModal && <ExamModal ids={selected} onClose={() => setExamModal(false)} onDone={(m) => { setExamModal(false); setSelected([]); setNotice(m); }} />}
    </>
  );
}

function ReviewModal({ item, onClose, onDone }: { item: BankItem; onClose: () => void; onDone: (m: string) => void }) {
  const source = item.hint_drafts?.map((d) => d.text) ?? item.hints;
  const [hints, setHints] = useState<string[]>([...source, "", "", ""].slice(0, 3));
  const flags = item.hint_drafts?.map((d) => d.flag) ?? [];
  const { run, busy, error } = useAction();
  const labels = ["Indice 1 — orientation", "Indice 2 — méthode", "Indice 3 — déblocage"];
  return (
    <Modal title="Indices progressifs" onClose={onClose}>
      <div className="stack">
        <div className="small"><LatexText text={item.question} /></div>
        <div className="small muted">Réponse attendue : <LatexText text={answerText(item)} /></div>
        {item.hints_status === "to_review" && <Notice>L&apos;énoncé a changé depuis la validation : vérifie que ces indices sont toujours justes.</Notice>}
        <ErrorBox message={error} />
        {hints.map((h, i) => (
          <Field key={i} label={labels[i]} hint={flags[i] ?? undefined}>
            {(id) => <textarea id={id} value={h} disabled={!item.editable} onChange={(e) => setHints(hints.map((x, j) => (j === i ? e.target.value : x)))} style={{ minHeight: 60, borderColor: flags[i] ? "var(--danger)" : undefined }} />}
          </Field>
        ))}
        {hints.some((h) => h.trim()) && <div className="card flat small stack tight">{hints.filter((h) => h.trim()).map((h, i) => <div key={i}><strong>Aperçu {i + 1} :</strong> <LatexText text={h} /></div>)}</div>}
        {item.editable && (
          <div className="row">
            <button className="btn primary" disabled={busy || !hints.some((h) => h.trim())} onClick={() => run(async () => { await api(`/exercises/${item.id}/hints`, { method: "PUT", body: { hints: hints.filter((h) => h.trim()) } }); onDone("Indices validés : ils sont maintenant proposés aux élèves, sans appel à l'IA."); })}>Valider</button>
            {item.hint_drafts && <button className="btn danger" disabled={busy} onClick={() => run(async () => { await api(`/exercises/${item.id}/hints/reject`, { method: "POST" }); onDone("Proposition rejetée."); })}>Rejeter la proposition</button>}
          </div>
        )}
      </div>
    </Modal>
  );
}

function ExamModal({ ids, onClose, onDone }: { ids: number[]; onClose: () => void; onDone: (m: string) => void }) {
  const { user } = useAuth();
  const classes = useApi<SchoolClass[]>("/classes");
  const mine = (classes.data ?? []).filter((c) => c.my_subject_id === user?.subject_id);
  const [f, setF] = useState({ class_id: "", title: "", duration_minutes: "30" });
  const [settings, setSettings] = useState(defaultSettings());
  const { run, busy, error } = useAction();
  return (
    <Modal title={`Évaluation (${ids.length} question${ids.length > 1 ? "s" : ""})`} onClose={onClose}>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); run(async () => {
        await api("/mock-exams", { body: { subject_id: user?.subject_id, class_id: Number(f.class_id), exercise_ids: ids, title: f.title || undefined, duration_minutes: Number(f.duration_minutes), ...settingsBody(settings) } });
        onDone("Évaluation créée : les élèves de la classe ont été prévenus.");
      }); }}>
        <ErrorBox message={error} />
        <Field label="Classe">{(id) => <select id={id} required value={f.class_id} onChange={(e) => setF({ ...f, class_id: e.target.value })}><option value="">Choisir…</option>{mine.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>}</Field>
        <Field label="Titre (facultatif)">{(id) => <input id={id} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}</Field>
        <Field label="Durée (minutes)">{(id) => <input id={id} type="number" min={5} max={240} value={f.duration_minutes} onChange={(e) => setF({ ...f, duration_minutes: e.target.value })} />}</Field>
        <EvaluationSettingsFields value={settings} onChange={setSettings} />
        <p className="small muted">Seules les questions du niveau de la classe sont retenues. La correction est automatique ; les réponses restent cachées pendant l&apos;épreuve.</p>
        <button className="btn primary" disabled={busy}>Créer</button>
      </form>
    </Modal>
  );
}
