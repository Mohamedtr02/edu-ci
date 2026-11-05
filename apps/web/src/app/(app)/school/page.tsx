"use client";
import Link from "next/link";
import { useState } from "react";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, Notice, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { pct } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { Level } from "@/lib/types";

const STATUS: Record<string, [string, "ok" | "warn" | "bad" | undefined]> = {
  pending: ["En cours de vérification", "warn"],
  active: ["Actif", "ok"],
  refused: ["Refusé", "bad"],
  suspended: ["Suspendu", "bad"],
};

type Sheet = { title: string; subtitle: string; rows: { full_name: string; username?: string; password?: string; code?: string }[]; note: string };

/** Fiche à imprimer (identifiants des élèves, code parent) : seule la fiche part à l'impression. */
function PrintSheet({ sheet, onClose }: { sheet: Sheet; onClose: () => void }) {
  return (
    <Modal title={sheet.title} onClose={onClose}>
      <div className="stack">
        <Notice kind="info">Ces informations ne seront plus affichées : imprime la fiche ou recopie-la maintenant.</Notice>
        <div className="print-sheet">
          <h2 style={{ marginBottom: 0 }}>{sheet.title}</h2>
          <p className="muted small">{sheet.subtitle}</p>
          <table>
            <thead>
              <tr><th>Élève</th>{sheet.rows[0]?.code ? <th>Code parent</th> : <><th>Identifiant</th><th>Mot de passe</th></>}</tr>
            </thead>
            <tbody>
              {sheet.rows.map((r) => (
                <tr key={r.full_name + (r.username ?? r.code)}>
                  <td>{r.full_name}</td>
                  {r.code ? <td><code style={{ fontSize: "1.2rem", fontWeight: 800 }}>{r.code}</code></td> : (
                    <><td><code>{r.username}</code></td><td><code>{r.password}</code></td></>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
          <p className="small">{sheet.note}</p>
        </div>
        <div className="row">
          <button className="btn primary" onClick={() => window.print()}>Imprimer</button>
          <button className="btn" onClick={onClose}>Fermer</button>
        </div>
      </div>
    </Modal>
  );
}

function Stats({ schoolId }: { schoolId: number }) {
  const { data, error, reload } = useApi<any>(`/schools/${schoolId}/stats`);
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const t = data.totals;
  return (
    <section className="stack">
      <div className="grid cols-4">
        <div className="card"><div className="muted small">Classes</div><div className="stat">{t.classes}</div></div>
        <div className="card"><div className="muted small">Élèves</div><div className="stat">{t.students}</div></div>
        <div className="card"><div className="muted small">Enseignants</div><div className="stat">{t.teachers}</div></div>
        <div className="card"><div className="muted small">Élèves actifs (7 jours)</div><div className="stat">{t.active_7d}</div></div>
      </div>
      {data.classes.length > 0 && (
        <div className="card table-wrap">
          <h2>Résultats par classe</h2>
          <table>
            <thead><tr><th>Classe</th><th>Élèves</th><th>Actifs (7 j)</th><th>Réussite aux exercices</th><th>Moyenne aux évaluations</th></tr></thead>
            <tbody>
              {data.classes.map((c: any) => (
                <tr key={c.id}>
                  <td><Link href={`/classes/${c.id}`}><strong>{c.name}</strong></Link><div className="muted small">{c.level_label} · {c.owner}</div></td>
                  <td>{c.students}</td>
                  <td>{c.active_7d}</td>
                  <td>{c.success_rate == null ? "—" : pct(c.success_rate)}</td>
                  <td>{c.mock_exam_average == null ? "—" : pct(c.mock_exam_average)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data.subjects.length > 0 && (
        <div className="card">
          <h2>Réussite par matière</h2>
          <ul className="list">
            {data.subjects.map((s: any) => (
              <li key={s.subject_id} className="row between"><span>{s.name}</span><span className="muted small">{pct(s.success_rate)} · {s.attempted} exercice(s) faits</span></li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function NewClass({ schoolId, teachers, onDone }: { schoolId: number; teachers: any[]; onDone: () => void }) {
  const meta = useApi<{ levels: (Level & { series: string[] })[] }>("/meta");
  const [form, setForm] = useState({ name: "", level: "6e", serie: "", teacher_id: "" });
  const series = meta.data?.levels.find((l) => l.code === form.level)?.series ?? [];
  const a = useAction();
  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        a.run(async () => {
          await api(`/schools/${schoolId}/classes`, { body: { name: form.name, level: form.level, serie: series.length ? form.serie : null, teacher_id: Number(form.teacher_id) } });
          setForm({ ...form, name: "" });
          onDone();
        });
      }}
    >
      <h3 style={{ margin: 0 }}>Nouvelle classe</h3>
      <ErrorBox message={a.error} />
      {teachers.length === 0 ? <p className="muted small">Valide d&apos;abord au moins un enseignant : chaque classe est confiée à un professeur principal.</p> : (
        <>
          <div className="grid cols-2">
            <Field label="Nom">{(id) => <input id={id} required minLength={2} maxLength={80} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="6ème A" />}</Field>
            <Field label="Niveau">{(id) => <select id={id} value={form.level} onChange={(e) => setForm({ ...form, level: e.target.value, serie: "" })}>{meta.data?.levels.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}</select>}</Field>
          </div>
          <div className="grid cols-2">
            {series.length > 0 && <Field label="Série">{(id) => <select id={id} required value={form.serie} onChange={(e) => setForm({ ...form, serie: e.target.value })}><option value="">Choisir…</option>{series.map((s) => <option key={s}>{s}</option>)}</select>}</Field>}
            <Field label="Professeur principal">
              {(id) => (
                <select id={id} required value={form.teacher_id} onChange={(e) => setForm({ ...form, teacher_id: e.target.value })}>
                  <option value="">Choisir…</option>
                  {teachers.map((t) => <option key={t.user_id} value={t.user_id}>{t.full_name}{t.subject && ` (${t.subject})`}</option>)}
                </select>
              )}
            </Field>
          </div>
          <div><button className="btn primary" disabled={a.busy}>Créer la classe</button></div>
        </>
      )}
    </form>
  );
}

function Students({ schoolId, classes, onSheet }: { schoolId: number; classes: any[]; onSheet: (s: Sheet) => void }) {
  const { data, error, reload } = useApi<any[]>(`/schools/${schoolId}/students`);
  const [classId, setClassId] = useState("");
  const [names, setNames] = useState("");
  const [filter, setFilter] = useState("");
  const [moved, setMoved] = useState<string | null>(null);
  const a = useAction();
  const lines = names.split("\n").map((n) => n.trim()).filter(Boolean);
  const shown = (data ?? []).filter((s) => !filter || String(s.class_id) === filter);
  return (
    <section className="card stack">
      <h2>Élèves</h2>
      <ErrorBox message={error ?? a.error} onRetry={reload} />
      {moved && <Notice kind="success">{moved}</Notice>}
      <details>
        <summary><strong>Créer des comptes élèves</strong> <span className="muted small">(élèves sans adresse e-mail : connexion par identifiant)</span></summary>
        <form
          className="stack mt"
          onSubmit={(e) => {
            e.preventDefault();
            a.run(async () => {
              const r = await api<any>(`/schools/${schoolId}/classes/${classId}/students`, { body: { names: lines } });
              setNames("");
              await reload();
              onSheet({ title: `Identifiants — ${r.class_name}`, subtitle: r.school_name, rows: r.students,
                        note: "Connexion sur Edu-CI avec l'identifiant et le mot de passe. L'élève peut ensuite ajouter sa propre adresse e-mail dans « Mon compte »." });
            });
          }}
        >
          <Field label="Classe">
            {(id) => <select id={id} required value={classId} onChange={(e) => setClassId(e.target.value)}><option value="">Choisir…</option>{classes.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>}
          </Field>
          <Field label="Noms des élèves" hint="Un élève par ligne (60 au maximum à la fois).">
            {(id) => <textarea id={id} rows={6} required value={names} onChange={(e) => setNames(e.target.value)} placeholder={"Aya Kouassi\nKoffi Yao"} />}
          </Field>
          <div><button className="btn primary" disabled={a.busy || !classId || lines.length === 0 || lines.length > 60}>Créer {lines.length || ""} compte(s)</button></div>
          <p className="muted small">Les élèves qui ont déjà un compte rejoignent leur classe avec son code élève (visible dans « Classes »).</p>
        </form>
      </details>
      {data && data.length === 0 ? <Empty>Aucun élève inscrit dans les classes de l&apos;établissement.</Empty> : (
        <>
          <select aria-label="Filtrer par classe" value={filter} onChange={(e) => setFilter(e.target.value)} style={{ width: "auto" }}>
            <option value="">Toutes les classes</option>
            {classes.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Élève</th><th>Classe</th><th>Parents</th><th /></tr></thead>
              <tbody>
                {shown.map((s) => (
                  <tr key={`${s.id}-${s.class_id}`}>
                    <td>{s.full_name}{s.username && <div className="muted small">Identifiant : {s.username}</div>}{!s.active && <Badge kind="bad">compte inactif</Badge>}</td>
                    <td>
                      <select
                        aria-label={`Classe de ${s.full_name}`}
                        value={s.class_id}
                        disabled={a.busy || classes.length < 2}
                        style={{ width: "auto" }}
                        onChange={(e) => {
                          const to = Number(e.target.value);
                          const name = classes.find((c) => c.id === to)?.name;
                          if (window.confirm(`Passer ${s.full_name} en ${name} ? Ses étapes de devoirs non faites de ${s.class_name} sont retirées.`))
                            a.run(async () => { const r = await api<{ detail: string }>(`/schools/${schoolId}/students/${s.id}/move`, { body: { from_class_id: s.class_id, to_class_id: to } }); setMoved(r.detail); await reload(); });
                        }}
                      >
                        {classes.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                      </select>
                    </td>
                    <td>{s.parents}</td>
                    <td>
                      <div className="row" style={{ flexWrap: "wrap" }}>
                        <button className="btn sm" disabled={a.busy} onClick={() => a.run(async () => {
                          const r = await api<any>(`/schools/${schoolId}/students/${s.id}/parent-code`, { method: "POST" });
                          onSheet({ title: `Code parent — ${r.full_name}`, subtitle: r.school_name, rows: [{ full_name: r.full_name, code: r.code }],
                                    note: `À saisir par le parent dans Edu-CI, rubrique « Mes enfants » → « J'ai un code de l'établissement ». Usage unique, valable jusqu'au ${new Date(r.expires_at).toLocaleDateString("fr-FR")}. Un code par parent.` });
                          await reload();
                        })}>Code parent</button>
                        {s.managed && !s.has_email && (
                          <button className="btn sm" disabled={a.busy} onClick={() => window.confirm(`Créer un nouveau mot de passe pour ${s.full_name} ? L'ancien ne marchera plus.`) && a.run(async () => {
                            const r = await api<any>(`/schools/${schoolId}/students/${s.id}/password`, { method: "POST" });
                            onSheet({ title: `Nouveau mot de passe — ${r.full_name}`, subtitle: "", rows: [r], note: "L'ancien mot de passe ne fonctionne plus." });
                          })}>Nouveau mot de passe</button>
                        )}
                        <button className="btn sm danger" disabled={a.busy} onClick={() => window.confirm(`Retirer ${s.full_name} de ${s.class_name} ? Son compte n'est pas supprimé.`) && a.run(async () => { await api(`/classes/${s.class_id}/members/${s.id}`, { method: "DELETE" }); await reload(); })}>Retirer</button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

/** Gestion d'un établissement par son administrateur : statistiques, classes, élèves, enseignants, code. */
function Manage({ schoolId }: { schoolId: number }) {
  const { user } = useAuth();
  const { data: s, error, reload } = useApi<any>(`/schools/${schoolId}`);
  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [tab, setTab] = useState<"stats" | "classes" | "students" | "teachers">("stats");
  const a = useAction();
  const act = (fn: () => Promise<unknown>) => a.run(async () => { await fn(); await reload(); });
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!s) return <Loading />;
  const pendingMembers = s.members.filter((m: any) => m.status === "pending");
  const activeMembers = s.members.filter((m: any) => m.status === "active");
  const teachers = activeMembers.filter((m: any) => m.account === "teacher");
  const pendingClasses = s.classes.filter((c: any) => c.status === "pending");
  const classes = s.classes.filter((c: any) => c.status === "approved");
  const TABS = [["stats", "Statistiques"], ["classes", "Classes"], ["students", "Élèves"], ["teachers", "Enseignants"]] as const;
  return (
    <div className="stack">
      <ErrorBox message={a.error} />
      {(pendingMembers.length > 0 || pendingClasses.length > 0) && (
        <section className="card">
          <h2>À valider</h2>
          <ul className="list">
            {pendingMembers.map((m: any) => (
              <li key={`m${m.user_id}`} className="row between">
                <span>Enseignant : <strong>{m.full_name}</strong> <span className="muted small">{m.subject && `${m.subject} · `}{m.email}</span></span>
                <span className="row">
                  <button className="btn sm primary" disabled={a.busy} onClick={() => act(() => api(`/schools/${schoolId}/members/${m.user_id}/approve`, { method: "POST" }))}>Accepter</button>
                  <button className="btn sm" disabled={a.busy} onClick={() => act(() => api(`/schools/${schoolId}/members/${m.user_id}`, { method: "DELETE" }))}>Refuser</button>
                </span>
              </li>
            ))}
            {pendingClasses.map((c: any) => (
              <li key={`c${c.id}`} className="row between">
                <span>Classe : <strong>{c.name}</strong> <span className="muted small">{c.level_label} · {c.member_count} élève(s) · {c.owner}</span></span>
                <span className="row">
                  <button className="btn sm primary" disabled={a.busy} onClick={() => act(() => api(`/schools/${schoolId}/classes/${c.id}/approve`, { method: "POST" }))}>Accepter</button>
                  <button className="btn sm" disabled={a.busy} onClick={() => act(() => api(`/classes/${c.id}/school`, { method: "DELETE" }))}>Refuser</button>
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
      <div className="row" role="tablist" style={{ flexWrap: "wrap" }}>
        {TABS.map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={`btn sm${tab === k ? " primary" : ""}`} onClick={() => setTab(k)}>{label}</button>
        ))}
      </div>
      {tab === "stats" && <Stats schoolId={schoolId} />}
      {tab === "classes" && (
        <section className="card stack">
          <h2>Classes</h2>
          {classes.length === 0 ? <Empty>Aucune classe pour l&apos;instant.</Empty> : (
            <ul className="list">
              {classes.map((c: any) => (
                <li key={c.id} className="row between" style={{ flexWrap: "wrap" }}>
                  <span><Link href={`/classes/${c.id}`}><strong>{c.name}</strong></Link> <span className="muted small">{c.level_label} · {c.member_count} élève(s)</span></span>
                  <span className="row" style={{ flexWrap: "wrap" }}>
                    <select
                      aria-label={`Professeur principal de ${c.name}`}
                      value={c.owner_id}
                      disabled={a.busy}
                      style={{ width: "auto" }}
                      onChange={(e) => act(() => api(`/schools/${schoolId}/classes/${c.id}/owner`, { body: { teacher_id: Number(e.target.value) } }))}
                    >
                      {!teachers.some((t: any) => t.user_id === c.owner_id) && <option value={c.owner_id}>{c.owner} (hors établissement)</option>}
                      {teachers.map((t: any) => <option key={t.user_id} value={t.user_id}>PP : {t.full_name}{t.subject && ` (${t.subject})`}</option>)}
                    </select>
                    <button className="btn sm" disabled={a.busy} onClick={() => window.confirm(`Détacher ${c.name} de l'établissement ? Elle redevient une classe indépendante, sans rien perdre.`) && act(() => api(`/classes/${c.id}/school`, { method: "DELETE" }))}>Détacher</button>
                  </span>
                </li>
              ))}
            </ul>
          )}
          <NewClass schoolId={schoolId} teachers={teachers} onDone={reload} />
          <p className="muted small">Les codes élèves et enseignants de chaque classe, ainsi que la corbeille, sont dans « Classes ».</p>
        </section>
      )}
      {tab === "students" && <Students schoolId={schoolId} classes={classes} onSheet={setSheet} />}
      {tab === "teachers" && (
        <>
          <section className="card stack tight">
            <h2>Code des enseignants</h2>
            <p style={{ margin: 0 }}><code style={{ fontSize: "1.3rem", fontWeight: 800 }}>{s.teacher_code}</code></p>
            <p className="muted small">À donner aux enseignants : ils créent leur compte enseignant, demandent à rejoindre avec ce code, et tu valides chaque demande.</p>
            <div><button className="btn sm" disabled={a.busy} onClick={() => window.confirm("Créer un nouveau code ? L'ancien ne fonctionnera plus.") && act(() => api(`/schools/${schoolId}/code`, { method: "POST" }))}>Nouveau code</button></div>
          </section>
          <section className="card">
            <h2>Équipe</h2>
            <ul className="list">
              {activeMembers.map((m: any) => (
                <li key={m.user_id} className="row between" style={{ flexWrap: "wrap" }}>
                  <span>
                    <strong>{m.full_name}</strong> {m.role === "admin" && <Badge kind="ok">Administrateur</Badge>}{" "}
                    <span className="muted small">{m.account === "school_admin" ? "Administration" : m.subject}{m.email && ` · ${m.email}`}</span>
                  </span>
                  {m.user_id !== user?.id && (
                    <span className="row">
                      {m.account === "teacher" && (
                        <button className="btn sm" disabled={a.busy} onClick={() => act(() => api(`/schools/${schoolId}/members/${m.user_id}/role`, { body: { role: m.role === "admin" ? "teacher" : "admin" } }))}>
                          {m.role === "admin" ? "Retirer l'administration" : "Nommer co-administrateur"}
                        </button>
                      )}
                      <button className="btn sm danger" disabled={a.busy} onClick={() => window.confirm(`Retirer ${m.full_name} de l'établissement ? Ses classes restent rattachées.`) && act(() => api(`/schools/${schoolId}/members/${m.user_id}`, { method: "DELETE" }))}>Retirer</button>
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </section>
        </>
      )}
      {sheet && <PrintSheet sheet={sheet} onClose={() => setSheet(null)} />}
    </div>
  );
}

function JoinOrRequest({ onDone, canJoin }: { onDone: () => void; canJoin: boolean }) {
  const [code, setCode] = useState("");
  const [form, setForm] = useState({ name: "", city: "", region: "", contact_phone: "", message: "" });
  const [ok, setOk] = useState<string | null>(null);
  const a = useAction();
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setForm({ ...form, [k]: e.target.value });
  return (
    <div className="stack">
      <ErrorBox message={a.error} />
      {ok && <Notice kind="success">{ok}</Notice>}
      {canJoin && (
        <form className="card stack" onSubmit={(e) => { e.preventDefault(); a.run(async () => { setOk((await api<{ detail: string }>("/schools/join", { body: { code } })).detail); setCode(""); onDone(); }); }}>
          <h2>Rejoindre mon établissement</h2>
          <Field label="Code de l'établissement" hint="Donné par l'administrateur de ton établissement sur Edu-CI.">
            {(id) => <input id={id} required minLength={4} maxLength={12} value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} style={{ maxWidth: 200 }} />}
          </Field>
          <div><button className="btn primary" disabled={a.busy}>Demander à rejoindre</button></div>
        </form>
      )}
      <details className="card">
        <summary><strong>{canJoin ? "Inscrire mon établissement" : "Inscrire un autre établissement"}</strong></summary>
        <form className="stack mt" onSubmit={(e) => { e.preventDefault(); a.run(async () => { setOk((await api<{ detail: string }>("/schools/requests", { body: form })).detail); setForm({ name: "", city: "", region: "", contact_phone: "", message: "" }); onDone(); }); }}>
          <p className="muted small">L&apos;équipe Edu-CI vérifie chaque demande (un appel est possible) avant de l&apos;activer. Tu en deviens ensuite l&apos;administrateur.</p>
          <Field label="Nom de l'établissement">{(id) => <input id={id} required minLength={3} maxLength={160} value={form.name} onChange={set("name")} placeholder="Lycée moderne de …" />}</Field>
          <div className="grid cols-2">
            <Field label="Ville">{(id) => <input id={id} required minLength={2} maxLength={80} value={form.city} onChange={set("city")} />}</Field>
            <Field label="Région (facultatif)">{(id) => <input id={id} maxLength={80} value={form.region} onChange={set("region")} />}</Field>
          </div>
          <Field label="Téléphone de l'établissement" hint="Pour la vérification.">{(id) => <input id={id} type="tel" maxLength={40} value={form.contact_phone} onChange={set("contact_phone")} />}</Field>
          <Field label="Ta fonction et un mot pour l'équipe (facultatif)">{(id) => <textarea id={id} rows={3} maxLength={2000} value={form.message} onChange={set("message")} />}</Field>
          <div><button className="btn primary" disabled={a.busy}>Envoyer la demande</button></div>
        </form>
      </details>
    </div>
  );
}

export default function SchoolPage() {
  const { user } = useAuth();
  const allowed = user?.role === "teacher" || user?.role === "school_admin";
  const { data, error, loading, reload } = useApi<any[]>(allowed ? "/schools/mine" : null);
  if (user && !allowed) return <Empty>Page réservée aux enseignants et aux administrateurs d&apos;établissement.</Empty>;
  const head = user?.role === "school_admin";
  const managed = (data ?? []).filter((s) => s.my_role === "admin" && s.my_status === "active" && s.status === "active");
  return (
    <>
      <PageHead
        title="Mon établissement"
        subtitle={head ? "Classes, enseignants, comptes élèves, codes parents et statistiques." : "Rattache-toi à ton établissement et à ses classes. Les élèves rejoignent toujours une classe avec son code."}
      />
      <ErrorBox message={error} onRetry={reload} />
      {loading && !data ? <Loading /> : (
        <div className="stack">
          {data && data.length > 0 && (
            <section className="card">
              <ul className="list">
                {data.map((s) => (
                  <li key={s.id} className="row between">
                    <span><strong>{s.name}</strong> <span className="muted small">· {s.city}</span></span>
                    <span className="row">
                      <Badge kind={STATUS[s.status]?.[1]}>{STATUS[s.status]?.[0] ?? s.status}</Badge>
                      <Badge kind={s.my_status === "active" ? "ok" : "warn"}>{s.my_role === "admin" ? "Administrateur" : "Enseignant"}{s.my_status === "pending" && " · en attente"}</Badge>
                    </span>
                  </li>
                ))}
              </ul>
              {data.some((s) => s.status === "pending") && (
                <p className="small muted">
                  L&apos;équipe Edu-CI vérifie la demande{user && !user.email_verified && " ; confirme d'abord ton adresse e-mail avec le lien reçu"}. Tu recevras une notification dès l&apos;activation.
                </p>
              )}
              {data.some((s) => s.status === "suspended") && <p className="small">Un établissement suspendu ne peut plus être géré ; ses classes continuent normalement. Écris à l&apos;assistance pour en savoir plus.</p>}
              {data.some((s) => s.status === "refused" && s.decision_note) && (
                <p className="small">Motif du refus : {data.find((s) => s.status === "refused")?.decision_note}</p>
              )}
            </section>
          )}
          {managed.map((s) => (
            <section key={s.id} className="stack">
              {managed.length > 1 && <h2 style={{ marginBottom: 0 }}>{s.name}</h2>}
              <Manage schoolId={s.id} />
            </section>
          ))}
          {(!head || data?.length === 0 || managed.length > 0) && <JoinOrRequest onDone={reload} canJoin={!head} />}
        </div>
      )}
    </>
  );
}
