"use client";
import { useEffect, useRef, useState } from "react";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, Notice, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { Level, LibraryDocument, Subject } from "@/lib/types";

interface DocMeta {
  kinds: { code: string; label: string }[];
  extensions: string[];
  max_upload_mb: number;
  exams: string[];
}

const STATUS: Record<LibraryDocument["status"], { label: string; kind?: "ok" | "warn" | "bad" }> = {
  processing: { label: "Indexation…", kind: "warn" },
  ready: { label: "Prêt pour l'IA", kind: "ok" },
  error: { label: "Erreur", kind: "bad" },
};

const sizeLabel = (n: number) => (n > 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} Mo` : `${Math.max(1, Math.round(n / 1024))} Ko`);

export default function DocumentsPage() {
  const { user } = useAuth();
  const [filters, setFilters] = useState({ kind: "", subject_id: "", level: "", q: "" });
  const docs = useApi<LibraryDocument[]>(user?.role === "admin" ? "/documents" : null, filters);
  const meta = useApi<DocMeta>(user?.role === "admin" ? "/documents/meta" : null);
  const subjects = useApi<Subject[]>("/subjects");
  const levels = useApi<{ levels: Level[] }>("/meta");
  const [uploading, setUploading] = useState(false);
  const [editing, setEditing] = useState<LibraryDocument | null>(null);
  const [preview, setPreview] = useState<LibraryDocument | null>(null);
  const { run, busy, error } = useAction();

  // Rafraîchit tant qu'un document est en cours d'indexation.
  const processing = docs.data?.some((d) => d.status === "processing");
  useEffect(() => {
    if (!processing) return;
    const t = setInterval(() => docs.reload(), 3000);
    return () => clearInterval(t);
  }, [processing, docs.reload]);

  if (user && user.role !== "admin") return <Empty>Page réservée aux administrateurs.</Empty>;
  const set = (k: keyof typeof filters) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setFilters({ ...filters, [k]: e.target.value });

  return (
    <>
      <PageHead
        title="Documents pédagogiques"
        subtitle="Cours, sujets d'examen et corrigés. Le tuteur IA y cherche les passages utiles pour répondre aux élèves (RAG)."
        actions={<button className="btn primary" onClick={() => setUploading(true)}>+ Ajouter des documents</button>}
      />
      <div className="row" style={{ marginBottom: "1rem" }}>
        <input aria-label="Rechercher" placeholder="Titre ou nom de fichier" value={filters.q} onChange={set("q")} style={{ maxWidth: 240 }} />
        <select aria-label="Type" value={filters.kind} onChange={set("kind")} style={{ width: "auto" }}>
          <option value="">Tous les types</option>
          {meta.data?.kinds.map((k) => <option key={k.code} value={k.code}>{k.label}</option>)}
        </select>
        <select aria-label="Matière" value={filters.subject_id} onChange={set("subject_id")} style={{ width: "auto" }}>
          <option value="">Toutes les matières</option>
          {subjects.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <select aria-label="Niveau" value={filters.level} onChange={set("level")} style={{ width: "auto" }}>
          <option value="">Tous les niveaux</option>
          {levels.data?.levels.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
        </select>
      </div>
      <ErrorBox message={docs.error ?? error} onRetry={docs.reload} />
      {docs.loading && !docs.data ? <Loading /> : docs.data && docs.data.length === 0 ? (
        <Empty action={<button className="btn primary" onClick={() => setUploading(true)}>Ajouter un premier document</button>}>
          Aucun document. Dépose des cours, des sujets d&apos;examen et leurs corrigés (PDF texte, Word, TXT).
        </Empty>
      ) : (
        <div className="table-wrap card" style={{ padding: 0 }}>
          <table>
            <thead><tr><th>Document</th><th>Type</th><th>Matière · niveau</th><th>État</th><th /></tr></thead>
            <tbody>
              {docs.data?.map((d) => (
                <tr key={d.id}>
                  <td>
                    <strong>{d.title}</strong>
                    <div className="small muted">{d.filename} · {sizeLabel(d.size)}{d.page_count ? ` · ${d.page_count} p.` : ""} · {fmtDate(d.created_at)}</div>
                    {d.related_title && <div className="small">↔ {d.related_title}</div>}
                  </td>
                  <td>{d.kind_label}{d.exam && <div className="small muted">{d.exam}{d.year ? ` ${d.year}` : ""}</div>}</td>
                  <td>{d.subject_name ?? "Toutes"} · {d.level_label ?? "tous niveaux"}</td>
                  <td>
                    <Badge kind={STATUS[d.status].kind}>{STATUS[d.status].label}</Badge>
                    {d.status === "ready" && <div className="small muted">{d.chunk_count} passage(s){d.embedding_model ? " · sémantique" : " · mots-clés"}</div>}
                    {d.error && <div className="small" style={{ color: d.status === "error" ? "var(--danger)" : undefined }}>{d.error}</div>}
                  </td>
                  <td>
                    <div className="row" style={{ flexWrap: "nowrap" }}>
                      <button className="btn sm" onClick={() => setPreview(d)} disabled={d.status !== "ready"}>Voir</button>
                      <button className="btn sm" onClick={() => setEditing(d)}>Modifier</button>
                      <a className="btn sm" href={`/api/v1/documents/${d.id}/file`}>Fichier</a>
                      {d.status !== "processing" && <button className="btn sm" disabled={busy} onClick={() => run(async () => { await api(`/documents/${d.id}/reprocess`, { method: "POST" }); await docs.reload(); })}>Réindexer</button>}
                      <button className="btn sm danger" disabled={busy} onClick={() => window.confirm(`Supprimer « ${d.title} » ?`) && run(async () => { await api(`/documents/${d.id}`, { method: "DELETE" }); await docs.reload(); })}>✕</button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <SearchTester subjects={subjects.data ?? []} levels={levels.data?.levels ?? []} />

      {uploading && meta.data && (
        <UploadModal meta={meta.data} subjects={subjects.data ?? []} levels={levels.data?.levels ?? []} docs={docs.data ?? []} onClose={() => { setUploading(false); docs.reload(); }} />
      )}
      {editing && meta.data && (
        <EditModal doc={editing} meta={meta.data} subjects={subjects.data ?? []} levels={levels.data?.levels ?? []} docs={docs.data ?? []} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); docs.reload(); }} />
      )}
      {preview && <PreviewModal doc={preview} onClose={() => setPreview(null)} />}
    </>
  );
}

function MetaFields({ f, set, meta, subjects, levels, docs, selfId }: { f: Record<string, string>; set: (k: string) => (e: React.ChangeEvent<any>) => void; meta: DocMeta; subjects: Subject[]; levels: Level[]; docs: LibraryDocument[]; selfId?: number }) {
  return (
    <>
      <div className="form-grid">
        <Field label="Type">{(id) => <select id={id} value={f.kind} onChange={set("kind")}>{meta.kinds.map((k) => <option key={k.code} value={k.code}>{k.label}</option>)}</select>}</Field>
        <Field label="Matière">{(id) => <select id={id} value={f.subject_id} onChange={set("subject_id")}><option value="">Toutes</option>{subjects.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>}</Field>
        <Field label="Niveau">{(id) => <select id={id} value={f.level} onChange={set("level")}><option value="">Tous</option>{levels.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}</select>}</Field>
        <Field label="Examen">{(id) => <select id={id} value={f.exam} onChange={set("exam")}><option value="">—</option>{meta.exams.map((e) => <option key={e}>{e}</option>)}</select>}</Field>
        <Field label="Année">{(id) => <input id={id} type="number" min={1950} max={2100} value={f.year} onChange={set("year")} />}</Field>
      </div>
      {(f.kind === "examen" || f.kind === "corrige") && (
        <Field label={f.kind === "examen" ? "Corrigé associé" : "Sujet associé"} hint="Le tuteur rapproche ainsi le sujet de sa correction.">
          {(id) => (
            <select id={id} value={f.related_id} onChange={set("related_id")}>
              <option value="">—</option>
              {docs.filter((d) => d.id !== selfId && (d.kind === "examen" || d.kind === "corrige")).map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}
            </select>
          )}
        </Field>
      )}
      <Field label="Description (facultatif)">{(id) => <textarea id={id} value={f.description} onChange={set("description")} style={{ minHeight: 60 }} />}</Field>
    </>
  );
}

function payload(f: Record<string, string>) {
  return {
    kind: f.kind,
    subject_id: f.subject_id ? Number(f.subject_id) : null,
    level: f.level || null,
    exam: f.exam || null,
    year: f.year ? Number(f.year) : null,
    description: f.description,
    related_id: f.related_id ? Number(f.related_id) : null,
  };
}

function UploadModal({ meta, subjects, levels, docs, onClose }: { meta: DocMeta; subjects: Subject[]; levels: Level[]; docs: LibraryDocument[]; onClose: () => void }) {
  const [files, setFiles] = useState<File[]>([]);
  const [title, setTitle] = useState("");
  const [f, setF] = useState<Record<string, string>>({ kind: "cours", subject_id: "", level: "", exam: "", year: "", description: "", related_id: "" });
  const [progress, setProgress] = useState<string[]>([]);
  const { run, busy, error } = useAction();
  const input = useRef<HTMLInputElement>(null);
  const set = (k: string) => (e: React.ChangeEvent<any>) => setF({ ...f, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    await run(async () => {
      const done: string[] = [];
      for (const file of files) {
        const form = new FormData();
        form.append("file", file);
        form.append("title", files.length === 1 && title.trim() ? title.trim() : file.name.replace(/\.[^.]+$/, ""));
        for (const [k, v] of Object.entries(payload(f))) if (v !== null && v !== "") form.append(k, String(v));
        await api("/documents", { form });
        done.push(file.name);
        setProgress([...done]);
      }
      onClose();
    });
  }

  return (
    <Modal title="Ajouter des documents" onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <ErrorBox message={error} />
        <Field label={`Fichiers (${meta.extensions.join(", ")} — ${meta.max_upload_mb} Mo max chacun)`} hint="Les PDF scannés (images) ne contiennent pas de texte : dépose une version texte.">
          {(id) => <input id={id} ref={input} type="file" multiple required accept={meta.extensions.join(",")} onChange={(e) => setFiles(Array.from(e.target.files ?? []))} />}
        </Field>
        {files.length <= 1 && <Field label="Titre" hint="Par défaut : le nom du fichier.">{(id) => <input id={id} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="BEPC 2023 — Mathématiques — corrigé" />}</Field>}
        {files.length > 1 && <Notice>{files.length} fichiers : ils recevront les mêmes informations ci-dessous, avec leur nom de fichier comme titre.</Notice>}
        <MetaFields f={f} set={set} meta={meta} subjects={subjects} levels={levels} docs={docs} />
        {progress.length > 0 && <p className="small muted">Envoyé : {progress.join(", ")}</p>}
        <button className="btn primary" disabled={busy || files.length === 0}>{busy ? "Envoi…" : "Envoyer et indexer"}</button>
      </form>
    </Modal>
  );
}

function EditModal({ doc, meta, subjects, levels, docs, onClose, onSaved }: { doc: LibraryDocument; meta: DocMeta; subjects: Subject[]; levels: Level[]; docs: LibraryDocument[]; onClose: () => void; onSaved: () => void }) {
  const [title, setTitle] = useState(doc.title);
  const [f, setF] = useState<Record<string, string>>({
    kind: doc.kind, subject_id: doc.subject_id ? String(doc.subject_id) : "", level: doc.level ?? "", exam: doc.exam ?? "",
    year: doc.year ? String(doc.year) : "", description: doc.description, related_id: doc.related_id ? String(doc.related_id) : "",
  });
  const { run, busy, error } = useAction();
  const set = (k: string) => (e: React.ChangeEvent<any>) => setF({ ...f, [k]: e.target.value });
  return (
    <Modal title="Modifier le document" onClose={onClose}>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); run(async () => { await api(`/documents/${doc.id}`, { method: "PATCH", body: { title, ...payload(f) } }); onSaved(); }); }}>
        <ErrorBox message={error} />
        <Field label="Titre">{(id) => <input id={id} required minLength={2} value={title} onChange={(e) => setTitle(e.target.value)} />}</Field>
        <MetaFields f={f} set={set} meta={meta} subjects={subjects} levels={levels} docs={docs} selfId={doc.id} />
        <button className="btn primary" disabled={busy}>Enregistrer</button>
      </form>
    </Modal>
  );
}

function PreviewModal({ doc, onClose }: { doc: LibraryDocument; onClose: () => void }) {
  const { data, error, loading } = useApi<{ position: number; page: number | null; content: string; embedded: boolean }[]>(`/documents/${doc.id}/chunks`);
  return (
    <Modal title={doc.title} onClose={onClose}>
      <p className="small muted">Texte extrait, tel que le tuteur le lit ({doc.chunk_count} passage(s)).</p>
      <ErrorBox message={error} />
      {loading ? <Loading /> : (
        <div className="stack tight" style={{ maxHeight: "60vh", overflow: "auto" }}>
          {data?.map((c) => (
            <div key={c.position} className="card flat small" style={{ whiteSpace: "pre-wrap" }}>
              <div className="muted">Passage {c.position + 1}{c.page ? ` · page ${c.page}` : ""}</div>
              {c.content}
            </div>
          ))}
        </div>
      )}
    </Modal>
  );
}

function SearchTester({ subjects, levels }: { subjects: Subject[]; levels: Level[] }) {
  const [q, setQ] = useState({ query: "", subject_id: "", level: "" });
  const [hits, setHits] = useState<any[] | null>(null);
  const { run, busy, error } = useAction();
  return (
    <section className="card mt stack">
      <h2>Tester la recherche du tuteur</h2>
      <p className="small muted">Pose une question comme un élève : voici les passages que l&apos;IA recevra pour répondre.</p>
      <form className="row" onSubmit={(e) => { e.preventDefault(); run(async () => setHits(await api("/documents/search", { body: { query: q.query, subject_id: q.subject_id ? Number(q.subject_id) : null, level: q.level || null } }))); }}>
        <input aria-label="Question" required minLength={2} placeholder="Corrigé exercice 2 BEPC 2023 maths" value={q.query} onChange={(e) => setQ({ ...q, query: e.target.value })} style={{ flex: 1, minWidth: 220 }} />
        <select aria-label="Matière" value={q.subject_id} onChange={(e) => setQ({ ...q, subject_id: e.target.value })} style={{ width: "auto" }}>
          <option value="">Toutes matières</option>
          {subjects.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <select aria-label="Niveau" value={q.level} onChange={(e) => setQ({ ...q, level: e.target.value })} style={{ width: "auto" }}>
          <option value="">Tous niveaux</option>
          {levels.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
        </select>
        <button className="btn" disabled={busy}>Chercher</button>
      </form>
      <ErrorBox message={error} />
      {hits && (hits.length === 0 ? <p className="muted">Aucun passage trouvé.</p> : (
        <ol className="stack tight" style={{ paddingLeft: "1.2rem" }}>
          {hits.map((h, i) => (
            <li key={i}>
              <strong>{h.title}</strong>{h.page ? ` · p. ${h.page}` : ""} <span className="muted small">({h.kind})</span>
              <div className="small" style={{ whiteSpace: "pre-wrap" }}>{h.content.length > 400 ? `${h.content.slice(0, 400)}…` : h.content}</div>
            </li>
          ))}
        </ol>
      ))}
    </section>
  );
}
