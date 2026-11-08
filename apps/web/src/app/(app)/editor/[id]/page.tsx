"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import LatexEditor, { type LatexEditorHandle } from "@/components/LatexEditor";
import LatexText from "@/components/LatexText";
import LessonBlocks, { type Block, type PreviewFigure } from "@/components/LessonBlocks";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, Notice, Tabs } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDateTime } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { SchoolClass } from "@/lib/types";

type Warn = { line: number; message: string; level: "warning" | "error" };
type Build = { id: number; status: "pending" | "ready" | "error"; errors: { line: number | null; message: string; file?: string | null }[]; figures: boolean[]; seconds: number | null; log_tail: string };
type Version = { id: number; number: number; note: string; created_at: string; current: boolean };
interface EditData {
  id: number; title: string; status: string; library: boolean; source: string; compiler: boolean;
  chapter: { id: number; title: string; level: string; series: string[]; subject_id: number };
  assets: { id: number; path: string; mime: string; size: number; width: number | null; height: number | null; description: string; kind: "image" | "texte"; latex: string }[];
  versions: Version[];
  build: Build | null;
}
type Tab = "apercu" | "exercices" | "pdf" | "fichiers" | "ia" | "versions";
type ExerciseSummary = {
  uid: string; number: number; title: string | null; line: number; auto_id: boolean;
  questions: { uid: string; label: string; format: string; status: "qcm" | "aucun" | "autoeval"; line: number; qcm: number; answer: boolean; correction: boolean; statement: string }[];
};

const SNIPPETS: [string, string][] = [
  ["Section", "\\section{Titre}\n"],
  ["Définition", "\\begin{definition}\n\n\\end{definition}\n"],
  ["Propriété", "\\begin{propriete}\n\n\\end{propriete}\n"],
  ["Théorème", "\\begin{theoreme}\n\n\\end{theoreme}\n"],
  ["Méthode", "\\begin{methode}[Titre]\n\n\\end{methode}\n"],
  ["Exemple", "\\begin{exemple}\n\n\\end{exemple}\n"],
  ["Exercice", "\\begin{exercice}[titre={Titre de l'exercice}]\nÉnoncé commun.\n\\begin{question}\n  Première question.\n  \\reponse{réponse attendue}\n  \\begin{qcm}{Énoncé du QCM}\n    \\bonne{bonne réponse}\n    \\mauvaise{réponse fausse}\n  \\end{qcm}\n\\end{question}\n\\begin{question}[type=demonstration]\n  Démontre que…\n  \\critere{étape attendue}\n\\end{question}\n\\correction{Correction détaillée de l'exercice.}\n\\end{exercice}\n"],
  ["Sous-question", "\\begin{question}\n  Énoncé.\n  \\reponse{réponse attendue}\n\\end{question}\n"],
  ["QCM", "\\begin{qcm}{Énoncé de la question}\n  \\bonne{bonne réponse}\n  \\mauvaise{réponse fausse}\n  \\mauvaise{réponse fausse}\n  \\indice{indice facultatif}\n\\end{qcm}\n"],
  ["QCM multiple", "\\begin{qcm}[partiel]{Énoncé (plusieurs réponses)}\n  \\bonne{…}\n  \\bonne{…}\n  \\mauvaise{…}\n\\end{qcm}\n"],
  ["Vrai / faux", "\\begin{vraifaux}{Affirmation}{vrai}\n  \\correction{…}\n\\end{vraifaux}\n"],
  ["Réponse numérique", "\\begin{numerique}[unite=cm]{Énoncé}{4}{0,01}\n  \\indice{…}\n\\end{numerique}\n"],
  ["Réponse courte", "\\begin{courte}{Question}{réponse ; variante acceptée}\n\\end{courte}\n"],
  ["Formule", "$  $"],
  ["Formule centrée", "\\[\n  \n\\]\n"],
  ["Fraction", "\\dfrac{a}{b}"],
  ["Racine", "\\sqrt{x}"],
  ["Système", "\\[\n\\left\\{\\begin{array}{l}\n  2x + y = 5 \\\\\n  x - y = 1\n\\end{array}\\right.\n\\]\n"],
  ["Liste", "\\begin{itemize}\n  \\item \n  \\item \n\\end{itemize}\n"],
  ["Tableau", "\\begin{center}\n\\begin{tabular}{|c|c|}\n\\hline\n$x$ & $f(x)$ \\\\ \\hline\n0 & 1 \\\\ \\hline\n\\end{tabular}\n\\end{center}\n"],
  ["Figure TikZ", "\\begin{center}\n\\begin{tikzpicture}\n  \\draw (0,0) -- (4,0) -- (2,3) -- cycle;\n\\end{tikzpicture}\n\\end{center}\n"],
  ["Courbe", "\\begin{center}\n\\begin{tikzpicture}\n\\begin{axis}[axis lines=middle, xlabel={$x$}, ylabel={$y$}, domain=-3:3, samples=100, grid=both]\n  \\addplot[thick, blue] {x^2 - 1};\n  \\addlegendentry{$f(x) = x^2 - 1$}\n\\end{axis}\n\\end{tikzpicture}\n\\end{center}\n"],
  ["Tableau de signes", "\\begin{center}\n\\begin{tikzpicture}\n\\tkzTabInit{$x$/1, $2x - 4$/1}{$-\\infty$, $2$, $+\\infty$}\n\\tkzTabLine{, -, z, +, }\n\\end{tikzpicture}\n\\end{center}\n"],
  ["Tableau de variations", "\\begin{center}\n\\begin{tikzpicture}\n\\tkzTabInit{$x$/1, $f'(x)$/1, $f(x)$/2}{$-\\infty$, $0$, $+\\infty$}\n\\tkzTabLine{, -, z, +, }\n\\tkzTabVar{+/ $+\\infty$, -/ $-1$, +/ $+\\infty$}\n\\end{tikzpicture}\n\\end{center}\n"],
];

/** Codes des figures TikZ de l'aperçu (blocs illustrés compris), pour ne redemander les figures que s'ils changent. */
function tikzSources(blocks: Block[]): string[] {
  return blocks.flatMap((b) => (b.type === "tikz" ? [b.source] : "items" in b && b.items ? tikzSources(b.items) : []));
}

export default function EditorPage() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const { data, error, loading, setData } = useApi<EditData>(`/lessons/${id}/edit`, undefined, { live: false });
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox message={error} />;
  if (!data || !user) return null;
  return <Editor initial={data} isAdmin={user.role === "admin"} onReload={setData} />;
}

function Editor({ initial, isAdmin, onReload }: { initial: EditData; isAdmin: boolean; onReload: (d: EditData) => void }) {
  const lessonId = initial.id;
  const editor = useRef<LatexEditorHandle>(null);
  const [source, setSource] = useState(initial.source);
  const [saved, setSaved] = useState<"ok" | "saving" | "dirty" | "error">("ok");
  const [preview, setPreview] = useState<{ meta: any; blocks: Block[]; warnings: Warn[]; exercises?: ExerciseSummary[] } | null>(null);
  const [previewSource, setPreviewSource] = useState("");
  const [figures, setFigures] = useState<PreviewFigure[] | null>(null);
  const [build, setBuild] = useState<Build | null>(initial.build);
  const [tab, setTab] = useState<Tab>("apercu");
  const [versions, setVersions] = useState<Version[]>(initial.versions);
  const [assets, setAssets] = useState(initial.assets);
  const [notice, setNotice] = useState<string | null>(null);
  const [publishing, setPublishing] = useState(false);
  const { run, busy, error, setError } = useAction();
  const latest = useRef(source);
  latest.current = source;

  // Enregistrement automatique du brouillon (1,5 s après la dernière frappe).
  const save = useCallback(async () => {
    setSaved("saving");
    try {
      await api(`/lessons/${lessonId}/draft`, { method: "PUT", body: { source: latest.current } });
      setSaved("ok");
    } catch {
      setSaved("error");
    }
  }, [lessonId]);
  useEffect(() => {
    if (source === initial.source && saved === "ok") return;
    setSaved("dirty");
    const t = setTimeout(save, 1500);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [source]);

  // Aperçu instantané (lecture du LaTeX par le serveur, sans compilation).
  useEffect(() => {
    const t = setTimeout(() => {
      api<{ meta: any; blocks: Block[]; warnings: Warn[]; exercises: ExerciseSummary[] }>("/latex/preview", { body: { source, lesson_id: lessonId } })
        .then((p) => { setPreview(p); setPreviewSource(source); })
        .catch(() => {});
    }, 500);
    return () => clearTimeout(t);
  }, [source, lessonId]);

  // Figures TikZ de l'aperçu, compilées seules (seules les figures nouvelles ou modifiées partent au compilateur).
  const figureSignature = useMemo(() => {
    const sources = tikzSources(preview?.blocks ?? []);
    return sources.length ? JSON.stringify([previewSource.split("\\begin{document}")[0], sources]) : "";
  }, [preview, previewSource]);
  useEffect(() => {
    if (!figureSignature) { setFigures([]); return; }
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const started = Date.now();
    // L'offre gratuite peut mettre plusieurs minutes (réveil, une compilation à la fois) : on attend jusqu'à 10 min,
    // en espaçant les vérifications, puis on le dit clairement au lieu de laisser « en préparation » indéfiniment.
    const giveUp = (list: PreviewFigure[]) => list.map((f) => (f.status === "pending"
      ? { ...f, status: "error" as const, error: "figure non reçue après 10 minutes (service de compilation surchargé ou en panne). Recharge la page pour réessayer, ou utilise « Compiler le PDF »." }
      : f));
    const ask = async () => {
      const elapsed = Date.now() - started;
      try {
        const r = await api<{ figures: PreviewFigure[] }>("/latex/figures", { body: { source: previewSource, lesson_id: lessonId } });
        if (stopped) return;
        const pending = r.figures.some((f) => f.status === "pending");
        if (pending && elapsed > 10 * 60_000) { setFigures(giveUp(r.figures)); return; }
        setFigures(r.figures);
        if (pending) timer = setTimeout(ask, elapsed < 30_000 ? 3000 : 6000);
      } catch {
        if (stopped) return;
        if (elapsed > 10 * 60_000) setFigures((f) => (f ? giveUp(f) : f));
        else timer = setTimeout(ask, 8000);
      }
    };
    timer = setTimeout(ask, 1500);
    return () => { stopped = true; clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [figureSignature, lessonId]);

  // Suivi d'une compilation en cours.
  useEffect(() => {
    if (build?.status !== "pending") return;
    const t = setInterval(() => api<Build>(`/builds/${build.id}`).then((b) => {
      setBuild(b);
      if (b.status !== "pending") setNotice(b.status === "ready" ? `PDF prêt (${b.seconds ?? "?"} s).` : "La compilation a échoué : voir l'onglet PDF.");
    }).catch(() => {}), 3000);
    return () => clearInterval(t);
  }, [build?.id, build?.status]);

  const flush = async () => {
    if (saved !== "ok") await save();
  };
  const warnings = preview?.warnings ?? [];
  const errors = warnings.filter((w) => w.level === "error");

  return (
    <>
      <div className="row between" style={{ marginBottom: "0.6rem" }}>
        <div>
          <div className="small muted"><Link href="/library">Bibliothèque</Link> › {initial.chapter.title}</div>
          <h1 style={{ margin: "0.1rem 0" }}>{preview?.meta?.lecon || initial.title}</h1>
          <div className="row">
            {initial.library ? <Badge kind="ok">Bibliothèque Edu-CI</Badge> : <Badge>Ma leçon</Badge>}
            {initial.status === "draft" && <Badge kind="warn">Brouillon</Badge>}
            {initial.status === "validated" && <Badge kind="ok">{initial.library ? "Validée" : "Publiée"}</Badge>}
            <span className="small muted">
              {saved === "ok" ? "Enregistré" : saved === "saving" ? "Enregistrement…" : saved === "dirty" ? "Modifications non enregistrées" : "Échec de l'enregistrement"}
            </span>
          </div>
        </div>
        <div className="row">
          <button
            className="btn"
            disabled={busy || !initial.compiler}
            title={initial.compiler ? "Compilation complète avec LaTeX (1 à 2 minutes sur l'hébergement gratuit)" : "Service de compilation non configuré"}
            onClick={() => run(async () => { await flush(); setBuild(await api<Build>(`/lessons/${lessonId}/compile`, { method: "POST" })); setTab("pdf"); })}
          >
            {build?.status === "pending" ? "Compilation…" : "Compiler le PDF"}
          </button>
          <button
            className="btn primary"
            disabled={busy || errors.length > 0}
            title={errors.length ? "Corrige d'abord les erreurs" : "Fige l'état actuel dans une nouvelle version"}
            onClick={() => run(async () => {
              await flush();
              const note = window.prompt("Note pour cette version (facultatif) :") ?? "";
              const v = await api<Version & { build: Build }>(`/lessons/${lessonId}/versions`, { body: { note } });
              setVersions((vs) => (vs.some((x) => x.id === v.id) ? vs : [v, ...vs]));
              setBuild(v.build);
              setNotice(`Version ${v.number} créée.`);
              setTab("versions");
            })}
          >
            Créer une version
          </button>
          {!initial.library && <button className="btn accent" disabled={busy || errors.length > 0} onClick={async () => { await flush(); setPublishing(true); }}>Publier à une classe</button>}
        </div>
      </div>
      <ErrorBox message={error} />
      {notice && <Notice kind="success">{notice}</Notice>}

      <div className="editor-grid">
        <div>
          <div className="editor-toolbar" aria-label="Insérer">
            {SNIPPETS.map(([label, s]) => <button key={label} className="btn sm" onClick={() => editor.current?.insert(s)}>{label}</button>)}
          </div>
          <LatexEditor ref={editor} value={initial.source} onChange={setSource} />
          <p className="small muted" style={{ marginTop: 6 }}>
            Astuce : tape <code>\</code> pour la complétion. Les blocs <code>definition</code>, <code>methode</code>, <code>exemple</code>, <code>qcm</code>… sont lus par la plateforme (recherche, tuteur, correction automatique).
          </p>
        </div>
        <div className="card editor-pane">
          <Tabs<Tab>
            value={tab}
            onChange={setTab}
            tabs={[
              { id: "apercu", label: `Aperçu${warnings.length ? ` (${warnings.length})` : ""}` },
              { id: "exercices", label: `Exercices${preview?.exercises?.length ? ` (${preview.exercises.length})` : ""}` },
              { id: "pdf", label: "PDF" },
              { id: "fichiers", label: `Fichiers (${assets.length})` },
              { id: "ia", label: "IA" },
              { id: "versions", label: `Versions (${versions.length})` },
            ]}
          />
          {tab === "apercu" && (
            <div className="stack">
              {warnings.length > 0 && (
                <div className={`alert ${errors.length ? "" : "info"}`}>
                  <ul style={{ margin: 0, paddingLeft: "1.1rem" }}>
                    {warnings.map((w, i) => (
                      <li key={i} className="editor-warn" onClick={() => editor.current?.gotoLine(w.line)}>
                        {w.level === "error" ? "Erreur" : "Attention"} ligne {w.line} : {w.message}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {!preview ? <Loading label="Lecture du LaTeX…" /> : preview.blocks.length === 0 ? <Empty>Rien à afficher pour l&apos;instant.</Empty> : (
                <LessonBlocks blocks={preview.blocks} macros={preview.meta?.macros} build={build?.status === "ready" ? build : null} previewFigures={figures ?? undefined} onLineClick={(l) => editor.current?.gotoLine(l)} />
              )}
              <p className="small muted">Aperçu immédiat, tel que l&apos;élève le verra sur téléphone. Les figures TikZ apparaissent après la frappe (de quelques secondes à une ou deux minutes sur l&apos;hébergement gratuit) ; la mise en page exacte est dans le PDF.</p>
            </div>
          )}
          {tab === "exercices" && (
            <ExercisesTab
              exercises={preview?.exercises ?? []}
              onLine={(l) => editor.current?.gotoLine(l)}
              onStamp={() => run(async () => {
                const r = await api<{ source: string; added: number }>("/latex/stamp-ids", { body: { source } });
                if (r.added) {
                  editor.current?.setValue(r.source);
                  setSource(r.source);
                }
                setNotice(r.added ? `${r.added} identifiant(s) ajouté(s) dans le LaTeX (Ctrl+Z pour annuler).` : "Tous les exercices et sous-questions ont déjà un identifiant.");
              })}
            />
          )}
          {tab === "pdf" && <PdfTab build={build} compiler={initial.compiler} onLine={(l) => editor.current?.gotoLine(l)} />}
          {tab === "fichiers" && (
            <FilesTab
              lessonId={lessonId}
              assets={assets}
              setAssets={setAssets}
              onInsert={(s) => editor.current?.insert(s)}
              onImported={(src) => { editor.current?.setValue(src); setSource(src); setNotice("Projet importé : vérifie l'aperçu puis crée une version."); }}
            />
          )}
          {tab === "ia" && (
            <AiTab
              lessonId={lessonId}
              isAdmin={isAdmin}
              source={source}
              onInsert={(snippet) => {
                const at = source.lastIndexOf("\\end{document}");
                const next = at < 0 ? `${source}\n${snippet}` : `${source.slice(0, at)}${snippet}\n${source.slice(at)}`;
                editor.current?.setValue(next);
                setSource(next);
                setNotice("Questions insérées à la fin de la leçon (Ctrl+Z pour annuler). Relis-les avant de créer une version.");
              }}
              onReplace={(src) => {
                editor.current?.setValue(src);
                setSource(src);
                setNotice("Leçon convertie par l'IA (Ctrl+Z pour revenir au texte précédent). Compare avec le document d'origine avant de valider.");
                setTab("apercu");
              }}
            />
          )}
          {tab === "versions" && (
            <VersionsTab
              versions={versions}
              library={initial.library}
              isAdmin={isAdmin}
              onValidate={(vid) => run(async () => {
                await api(`/lessons/${lessonId}/validate`, { body: { version_id: vid } });
                setVersions((vs) => vs.map((v) => ({ ...v, current: v.id === vid })));
                onReload({ ...initial, status: "validated" });
                setNotice("Version validée : elle est maintenant visible des élèves dans la bibliothèque.");
              })}
            />
          )}
        </div>
      </div>
      {publishing && (
        <PublishModal
          lessonId={lessonId}
          subjectId={initial.chapter.subject_id}
          onClose={() => setPublishing(false)}
          onDone={(msg) => { setPublishing(false); setNotice(msg); setError(null); }}
        />
      )}
    </>
  );
}

function PdfTab({ build, compiler, onLine }: { build: Build | null; compiler: boolean; onLine: (l: number) => void }) {
  if (!compiler) return <Notice>Le service de compilation PDF n&apos;est pas configuré sur ce serveur. L&apos;aperçu et la publication fonctionnent quand même.</Notice>;
  if (!build) return <Empty>Clique sur « Compiler le PDF » pour produire le document avec LaTeX.</Empty>;
  if (build.status === "pending") return <Loading label="Compilation en cours (1 à 2 minutes sur l'hébergement gratuit)…" />;
  if (build.status === "error")
    return (
      <div className="stack">
        <div className="alert">
          <strong>La compilation a échoué.</strong>
          <ul style={{ margin: "0.4rem 0 0", paddingLeft: "1.1rem" }}>
            {build.errors.map((e, i) => (
              <li key={i} className={e.line && !e.file ? "editor-warn" : undefined} onClick={() => e.line && !e.file && onLine(e.line)}>
                {e.file ? `Fichier ${e.file}, ligne ${e.line} : ` : e.line ? `Ligne ${e.line} : ` : ""}{e.message}
              </li>
            ))}
          </ul>
        </div>
        {build.log_tail && <details><summary className="small">Journal de compilation</summary><pre className="small" style={{ whiteSpace: "pre-wrap" }}>{build.log_tail}</pre></details>}
      </div>
    );
  return (
    <div className="stack tight">
      <div className="row between"><span className="small muted">Compilé en {build.seconds ?? "?"} s</span><a className="btn sm" href={`/api/v1/builds/${build.id}/pdf`} target="_blank" rel="noreferrer">Ouvrir le PDF</a></div>
      <iframe title="PDF de la leçon" src={`/api/v1/builds/${build.id}/pdf`} style={{ width: "100%", height: "70vh", border: "1px solid var(--line)", borderRadius: 8 }} />
    </div>
  );
}

type Asset = EditData["assets"][number];
type ImportReport = { main: string; imported: string[]; ignored: string[]; warnings: Warn[]; source: string; assets: Asset[] };

function FilesTab({ lessonId, assets, setAssets, onInsert, onImported }: {
  lessonId: number; assets: Asset[]; setAssets: (a: Asset[]) => void; onInsert: (s: string) => void; onImported: (source: string) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [path, setPath] = useState("");
  const [report, setReport] = useState<ImportReport | null>(null);
  const { run, busy, error } = useAction();
  const images = assets.filter((a) => a.kind === "image");
  const texts = assets.filter((a) => a.kind === "texte");
  const replace = (a: Asset) => setAssets([...assets.filter((x) => x.path !== a.path), a].sort((x, y) => x.path.localeCompare(y.path)));

  return (
    <div className="stack">
      <ErrorBox message={error} />
      <section className="card flat stack tight">
        <strong>Importer un projet LaTeX</strong>
        <span className="small muted">Un fichier .tex, ou une archive .zip avec le fichier principal, ses images et ses fichiers inclus (sous-dossiers compris). Le brouillon actuel est remplacé.</span>
        <input type="file" accept=".zip,.tex" disabled={busy} onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (!f || !window.confirm(`Importer « ${f.name} » ? Le contenu actuel de l'éditeur sera remplacé (les versions déjà créées ne changent pas).`)) return;
          run(async () => {
            const form = new FormData();
            form.append("file", f);
            const r = await api<ImportReport>(`/lessons/${lessonId}/import`, { form });
            setReport(r);
            setAssets(r.assets);
            onImported(r.source);
          });
        }} />
        {report && (
          <div className={`alert ${report.warnings.some((w) => w.level === "error") ? "" : "success"} small`}>
            Fichier principal : <code>{report.main}</code> · {report.imported.length} fichier(s) importé(s).
            {report.ignored.length > 0 && <div>Ignorés : {report.ignored.join(" ; ")}</div>}
            {report.warnings.length > 0 && <ul style={{ margin: "0.3rem 0 0", paddingLeft: "1.1rem" }}>{report.warnings.map((w, i) => <li key={i}>Ligne {w.line} : {w.message}</li>)}</ul>}
          </div>
        )}
      </section>

      <form className="stack tight" onSubmit={(e) => {
        e.preventDefault();
        if (!file) return;
        run(async () => {
          const form = new FormData();
          form.append("file", file);
          form.append("path", path || `images/${file.name}`);
          const a = await api<Asset>(`/lessons/${lessonId}/assets`, { form });
          replace(a);
          if (a.latex) onInsert(a.latex);
          setFile(null);
          setPath("");
        });
      }}>
        <strong className="small">Ajouter un fichier</strong>
        <input type="file" accept=".png,.jpg,.jpeg,.svg,.pdf,.tex,.sty" onChange={(e) => {
          const f = e.target.files?.[0] ?? null;
          setFile(f);
          if (f) setPath(`${/\.(tex|sty)$/i.test(f.name) ? "" : "images/"}${f.name.replace(/[^A-Za-z0-9._-]/g, "-")}`);
        }} />
        <Field label="Chemin dans le LaTeX" hint="Identique à celui de \includegraphics ou \input.">{(fid) => <input id={fid} value={path} onChange={(e) => setPath(e.target.value)} placeholder="images/triangle.png" />}</Field>
        <div><button className="btn primary sm" disabled={busy || !file}>Ajouter et insérer</button></div>
      </form>

      {images.length === 0 && texts.length === 0 && <p className="muted small">Aucun fichier.</p>}
      {images.map((a) => <ImageRow key={a.id} asset={a} onInsert={onInsert} onChange={replace} onRemove={() => setAssets(assets.filter((x) => x.id !== a.id))} />)}
      {texts.length > 0 && (
        <ul className="list">
          {texts.map((a) => (
            <li key={a.id} className="row between">
              <span><code>{a.path}</code> <span className="small muted">{Math.ceil(a.size / 1024)} Ko</span></span>
              <span className="row">
                {a.latex && <button className="btn sm" onClick={() => onInsert(a.latex)}>Insérer</button>}
                <a className="btn sm" href={`/api/v1/lesson-assets/${a.id}`} target="_blank" rel="noreferrer">Voir</a>
                <RemoveButton asset={a} onRemoved={() => setAssets(assets.filter((x) => x.id !== a.id))} />
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function RemoveButton({ asset, onRemoved }: { asset: Asset; onRemoved: () => void }) {
  const { run, busy } = useAction();
  return <button className="btn sm danger" disabled={busy} onClick={() => window.confirm(`Retirer ${asset.path} ? Les versions déjà créées le gardent.`) && run(async () => { await api(`/lesson-assets/${asset.id}`, { method: "DELETE" }); onRemoved(); })}>✕</button>;
}

function ImageRow({ asset, onInsert, onChange, onRemove }: { asset: Asset; onInsert: (s: string) => void; onChange: (a: Asset) => void; onRemove: () => void }) {
  const [description, setDescription] = useState(asset.description);
  const { run, busy, error } = useAction();
  const dirty = description !== asset.description;
  return (
    <article className="card flat row" style={{ alignItems: "flex-start", flexWrap: "nowrap", gap: "0.8rem" }}>
      {asset.mime === "application/pdf"
        ? <div className="lx-placeholder" style={{ width: 96, flex: "none" }}>PDF</div>
        : <img src={`/api/v1/lesson-assets/${asset.id}`} alt={asset.description || asset.path} style={{ width: 96, height: 72, objectFit: "contain", background: "#fff", borderRadius: 6, flex: "none" }} />}
      <div className="grow stack tight">
        <div className="row between">
          <code className="small">{asset.path}</code>
          <span className="small muted">{asset.width && asset.height ? `${asset.width}×${asset.height} px · ` : ""}{Math.ceil(asset.size / 1024)} Ko</span>
        </div>
        <ErrorBox message={error} />
        <input aria-label={`Description de ${asset.path}`} placeholder="Description (texte alternatif, aussi lue par le tuteur)" value={description} maxLength={500} onChange={(e) => setDescription(e.target.value)} />
        <div className="row">
          {dirty && <button className="btn sm primary" disabled={busy} onClick={() => run(async () => onChange(await api<Asset>(`/lesson-assets/${asset.id}`, { method: "PATCH", body: { description } })))}>Enregistrer la description</button>}
          <button className="btn sm" onClick={() => onInsert(asset.latex)}>Insérer</button>
          <RemoveButton asset={asset} onRemoved={onRemove} />
        </div>
      </div>
    </article>
  );
}

function VersionsTab({ versions, library, isAdmin, onValidate }: { versions: Version[]; library: boolean; isAdmin: boolean; onValidate: (id: number) => void }) {
  if (versions.length === 0) return <Empty>Aucune version. « Créer une version » fige l&apos;état actuel : c&apos;est elle qui est validée ou publiée, et elle ne change plus ensuite.</Empty>;
  return (
    <ul className="list">
      {versions.map((v) => (
        <li key={v.id} className="row between">
          <span>
            <strong>Version {v.number}</strong> {v.current && <Badge kind="ok">{library ? "Validée (visible des élèves)" : "Version courante"}</Badge>}
            <div className="small muted">{fmtDateTime(v.created_at)}{v.note && ` — ${v.note}`}</div>
          </span>
          {library && isAdmin && !v.current && <button className="btn sm primary" onClick={() => onValidate(v.id)}>Valider</button>}
        </li>
      ))}
    </ul>
  );
}

function PublishModal({ lessonId, subjectId, onClose, onDone }: { lessonId: number; subjectId: number; onClose: () => void; onDone: (msg: string) => void }) {
  const classes = useApi<SchoolClass[]>("/classes");
  const mine = (classes.data ?? []).filter((c) => c.my_subject_id === subjectId);
  const [classId, setClassId] = useState("");
  const { run, busy, error } = useAction();
  return (
    <Modal title="Publier à une classe" onClose={onClose}>
      <div className="stack">
        <p className="small muted">La leçon est figée dans une nouvelle version : tes modifications ultérieures ne changeront pas ce que la classe a reçu, jusqu&apos;à ce que tu republies.</p>
        <ErrorBox message={error} />
        {classes.loading ? <Loading /> : mine.length === 0 ? <Empty>Aucune de tes classes dans cette matière.</Empty> : (
          <Field label="Classe">{(fid) => <select id={fid} value={classId} onChange={(e) => setClassId(e.target.value)}><option value="">Choisir…</option>{mine.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.level_label})</option>)}</select>}</Field>
        )}
        <button className="btn primary" disabled={busy || !classId} onClick={() => run(async () => {
          const r = await api<{ version_number: number }>(`/classes/${classId}/publications`, { body: { lesson_id: lessonId } });
          onDone(`Leçon publiée (version ${r.version_number}). Les élèves de la classe ont été prévenus.`);
        })}>Publier</button>
      </div>
    </Modal>
  );
}

type AiDraft = { latex: string; warnings: { line: number | null; message: string; level: string }[]; questions: number; cached: boolean; truncated: boolean };
const QUESTION_TYPES: [string, string][] = [["qcm", "QCM"], ["vraifaux", "Vrai / faux"], ["numerique", "Réponse numérique"], ["courte", "Réponse courte"]];

function AiWarnings({ warnings }: { warnings: AiDraft["warnings"] }) {
  if (!warnings.length) return null;
  return <ul style={{ margin: "0.3rem 0 0", paddingLeft: "1.1rem" }}>{warnings.map((w, i) => <li key={i}>{w.line ? `Ligne ${w.line} : ` : ""}{w.message}</li>)}</ul>;
}

function AiTab({ lessonId, isAdmin, source, onInsert, onReplace }: {
  lessonId: number; isAdmin: boolean; source: string; onInsert: (s: string) => void; onReplace: (s: string) => void;
}) {
  const [count, setCount] = useState(5);
  const [types, setTypes] = useState<string[]>(["qcm", "numerique"]);
  const [difficulty, setDifficulty] = useState("");
  const [instructions, setInstructions] = useState("");
  const [draft, setDraft] = useState<AiDraft | null>(null);
  const [converted, setConverted] = useState<AiDraft | null>(null);
  const [documentId, setDocumentId] = useState("");
  const [documents, setDocuments] = useState<{ id: number; title: string; kind_label: string; status: string }[]>([]);
  const { run, busy, error } = useAction();

  useEffect(() => {
    if (isAdmin) api<typeof documents>("/documents").then(setDocuments).catch(() => {});
  }, [isAdmin]);

  const convert = (form: FormData, label: string) => {
    if (!window.confirm(`Convertir « ${label} » en leçon ? Le contenu actuel de l'éditeur sera remplacé (Ctrl+Z pour revenir en arrière).`)) return;
    run(async () => {
      const r = await api<AiDraft>(`/lessons/${lessonId}/ai/import-document`, { form });
      setConverted(r);
      onReplace(r.latex);
    });
  };
  const ready = documents.filter((d) => d.status === "ready");

  return (
    <div className="stack">
      <ErrorBox message={error} />
      <p className="small muted">Chaque demande est un appel payant au fournisseur d&apos;IA choisi par l&apos;administrateur (compté dans le budget). Rien n&apos;est publié : tu relis et corriges avant de créer une version.</p>

      <section className="card flat stack tight">
        <strong>Générer des exercices à partir de la leçon</strong>
        <div className="row">
          <Field label="Nombre">{(fid) => <input id={fid} type="number" min={1} max={10} value={count} onChange={(e) => setCount(Number(e.target.value))} style={{ width: 80 }} />}</Field>
          <Field label="Difficulté">{(fid) => (
            <select id={fid} value={difficulty} onChange={(e) => setDifficulty(e.target.value)}>
              <option value="">Variée</option>
              <option value="1">1 - application directe</option>
              <option value="2">2 - raisonnement</option>
              <option value="3">3 - approfondissement</option>
            </select>
          )}</Field>
        </div>
        <div className="row">
          {QUESTION_TYPES.map(([id, label]) => (
            <label key={id} className="row small" style={{ gap: 4 }}>
              <input type="checkbox" checked={types.includes(id)} onChange={(e) => setTypes(e.target.checked ? [...types, id] : types.filter((t) => t !== id))} /> {label}
            </label>
          ))}
        </div>
        <Field label="Consignes (facultatif)">{(fid) => <input id={fid} value={instructions} maxLength={500} onChange={(e) => setInstructions(e.target.value)} placeholder="ex. : situations de la vie courante, prix en FCFA" />}</Field>
        <div>
          <button className="btn primary sm" disabled={busy || types.length === 0 || count < 1 || count > 10} onClick={() => run(async () => {
            setDraft(await api<AiDraft>(`/lessons/${lessonId}/ai/exercises`, { body: { count, types, difficulty: difficulty ? Number(difficulty) : null, instructions, source } }));
          })}>{busy ? "Patiente…" : "Générer"}</button>
        </div>
        {draft && (
          <div className="stack tight">
            <div className={`alert ${draft.warnings.some((w) => w.level === "error") ? "" : "success"} small`}>
              {draft.questions} question(s) lue(s) par la plateforme.
              <AiWarnings warnings={draft.warnings} />
            </div>
            <pre className="small ai-draft">{draft.latex}</pre>
            <div className="row">
              <button className="btn sm primary" onClick={() => { onInsert(draft.latex); setDraft(null); }}>Insérer à la fin de la leçon</button>
              <button className="btn sm" onClick={() => setDraft(null)}>Ignorer</button>
            </div>
            <span className="small muted">Vérifie chaque réponse : l&apos;IA peut se tromper, surtout dans les calculs.</span>
          </div>
        )}
      </section>

      <section className="card flat stack tight">
        <strong>Convertir un document en leçon</strong>
        <span className="small muted">PDF contenant du texte (pas un scan), Word ou texte. L&apos;IA recopie le cours en LaTeX educi ; les exercices dont le corrigé figure dans le document deviennent des questions corrigées automatiquement. Les figures sont signalées « % FIGURE », à refaire.</span>
        <input type="file" accept=".pdf,.docx,.txt,.md" disabled={busy} onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (!f) return;
          const form = new FormData();
          form.append("file", f);
          convert(form, f.name);
        }} />
        {ready.length > 0 && (
          <div className="row">
            <select value={documentId} onChange={(e) => setDocumentId(e.target.value)} aria-label="Document déposé">
              <option value="">… ou un document déjà déposé</option>
              {ready.map((d) => <option key={d.id} value={d.id}>{d.title} ({d.kind_label})</option>)}
            </select>
            <button className="btn sm" disabled={busy || !documentId} onClick={() => {
              const form = new FormData();
              form.append("document_id", documentId);
              convert(form, ready.find((d) => String(d.id) === documentId)?.title ?? "document");
            }}>Convertir</button>
          </div>
        )}
        {busy && <Loading label="L'IA travaille (jusqu'à une ou deux minutes pour un long document)…" />}
        {converted && (
          <div className="alert info small">
            Conversion {converted.cached ? "reprise du cache (aucun nouvel appel payant)" : "terminée"} : {converted.questions} question(s).
            <AiWarnings warnings={converted.warnings} />
          </div>
        )}
      </section>
    </div>
  );
}


const STATUS: Record<string, { icon: string; label: string }> = {
  qcm: { icon: "✅", label: "corrigée automatiquement" },
  autoeval: { icon: "📝", label: "auto-évaluation (démonstration)" },
  aucun: { icon: "🔴", label: "aucun QCM" },
};

/** Exercices et sous-questions de la leçon : couverture par les QCM, identifiants, vérifications. */
function ExercisesTab({ exercises, onLine, onStamp }: { exercises: ExerciseSummary[]; onLine: (l: number) => void; onStamp: () => void }) {
  if (exercises.length === 0)
    return (
      <Empty>
        Aucun exercice structuré. Écris {"\\begin{exercice}[id=ex1, titre={…}]"} avec des {"\\begin{question}"} pour que chaque sous-question soit suivie
        (QCM, réponse attendue avec {"\\reponse{…}"}, correction).
      </Empty>
    );
  const all = exercises.flatMap((e) => e.questions);
  const missingIds = exercises.some((e) => e.auto_id);
  return (
    <div className="stack">
      <div className="row between">
        <span className="small">
          {all.length} sous-question(s) : {all.filter((q) => q.status === "qcm").length} ✅ · {all.filter((q) => q.status === "autoeval").length} 📝 · {all.filter((q) => q.status === "aucun").length} 🔴
        </span>
        <button className={`btn sm ${missingIds ? "primary" : ""}`} onClick={onStamp} title="Ajoute id=… aux exercices et sous-questions qui n'en ont pas : les réponses des élèves y restent rattachées même si tu réorganises.">Numéroter</button>
      </div>
      {missingIds && <Notice>Des exercices n&apos;ont pas encore d&apos;identifiant : clique sur « Numéroter » avant de valider, pour que les réponses des élèves restent rattachées aux bonnes questions.</Notice>}
      {exercises.map((e) => (
        <section key={e.uid} className="card flat stack tight">
          <div className="row between">
            <strong className="editor-warn" onClick={() => onLine(e.line)}>Exercice {e.number}{e.title ? ` — ${e.title}` : ""}</strong>
            <code className="small">{e.auto_id ? "sans id" : e.uid}</code>
          </div>
          {e.questions.length === 0 ? <span className="small muted">Aucune sous-question.</span> : (
            <ul className="list small">
              {e.questions.map((q) => (
                <li key={q.uid} className="editor-warn" onClick={() => onLine(q.line)} title={STATUS[q.status].label}>
                  {STATUS[q.status].icon} <strong>{q.label})</strong> {q.statement ? <span className="clamp2"><LatexText text={q.statement} /></span> : <span className="muted">(sans texte)</span>}
                  <div className="muted">
                    {STATUS[q.status].label}{q.qcm > 1 ? ` (${q.qcm} QCM)` : ""} · {q.answer ? "réponse attendue ✓" : "pas de \\reponse"} · {q.correction ? "correction ✓" : "pas de correction"}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      ))}
      <p className="small muted">Les vérifications détaillées (QCM qui ne correspond pas à la réponse attendue, identifiants en double…) sont dans l&apos;onglet Aperçu ; une erreur empêche de créer une version.</p>
    </div>
  );
}
