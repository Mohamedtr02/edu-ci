"use client";
import Link from "next/link";
import { useState } from "react";
import { Badge, Empty, ErrorBox, Field, Loading, Notice, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction, useApi } from "@/lib/hooks";

const STATUS: Record<string, [string, "ok" | "warn" | "bad" | undefined]> = {
  pending: ["En cours de vérification", "warn"],
  active: ["Actif", "ok"],
  refused: ["Refusé", "bad"],
  suspended: ["Suspendu", "bad"],
};

/** Gestion d'un établissement par son administrateur : code, enseignants, classes rattachées. */
function Manage({ schoolId }: { schoolId: number }) {
  const { user } = useAuth();
  const { data: s, error, reload } = useApi<any>(`/schools/${schoolId}`);
  const a = useAction();
  const act = (fn: () => Promise<unknown>) => a.run(async () => { await fn(); await reload(); });
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!s) return <Loading />;
  const pendingMembers = s.members.filter((m: any) => m.status === "pending");
  const activeMembers = s.members.filter((m: any) => m.status === "active");
  const pendingClasses = s.classes.filter((c: any) => c.status === "pending");
  const classes = s.classes.filter((c: any) => c.status === "approved");
  const students = classes.reduce((n: number, c: any) => n + c.member_count, 0);
  return (
    <div className="stack">
      <ErrorBox message={a.error} />
      <div className="grid cols-3">
        <div className="card"><div className="muted small">Classes</div><div className="stat">{classes.length}</div></div>
        <div className="card"><div className="muted small">Élèves inscrits</div><div className="stat">{students}</div></div>
        <div className="card"><div className="muted small">Enseignants</div><div className="stat">{activeMembers.length}</div></div>
      </div>
      <section className="card stack tight">
        <h2>Code des enseignants</h2>
        <p style={{ margin: 0 }}><code style={{ fontSize: "1.3rem", fontWeight: 800 }}>{s.teacher_code}</code></p>
        <p className="muted small">À donner aux enseignants de l&apos;établissement : ils demandent à rejoindre avec ce code, tu valides chaque demande. Les élèves, eux, rejoignent les classes avec le code de leur classe.</p>
        <div><button className="btn sm" disabled={a.busy} onClick={() => window.confirm("Créer un nouveau code ? L'ancien ne fonctionnera plus.") && act(() => api(`/schools/${schoolId}/code`, { method: "POST" }))}>Nouveau code</button></div>
      </section>
      {(pendingMembers.length > 0 || pendingClasses.length > 0) && (
        <section className="card">
          <h2>À valider</h2>
          <ul className="list">
            {pendingMembers.map((m: any) => (
              <li key={`m${m.user_id}`} className="row between">
                <span>Enseignant : <strong>{m.full_name}</strong> <span className="muted small">{m.email}</span></span>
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
      <section className="card">
        <h2>Classes</h2>
        {classes.length === 0 ? <Empty>Aucune classe rattachée. Les enseignants membres rattachent leurs classes depuis « Classes ».</Empty> : (
          <ul className="list">
            {classes.map((c: any) => (
              <li key={c.id} className="row between">
                <span><Link href={`/classes/${c.id}`}><strong>{c.name}</strong></Link> <span className="muted small">{c.level_label} · {c.member_count} élève(s) · {c.owner}</span></span>
                <button className="btn sm" disabled={a.busy} onClick={() => window.confirm(`Détacher ${c.name} de l'établissement ? Elle redevient une classe indépendante, sans rien perdre.`) && act(() => api(`/classes/${c.id}/school`, { method: "DELETE" }))}>Détacher</button>
              </li>
            ))}
          </ul>
        )}
        <p className="muted small">Ouvre une classe pour voir ses résultats. Pour supprimer une classe (corbeille, restaurable 30 jours), passe par « Classes ».</p>
      </section>
      <section className="card">
        <h2>Enseignants</h2>
        <ul className="list">
          {activeMembers.map((m: any) => (
            <li key={m.user_id} className="row between">
              <span><strong>{m.full_name}</strong> {m.role === "admin" && <Badge kind="ok">Administrateur</Badge>} <span className="muted small">{m.email}</span></span>
              {m.user_id !== user?.id && (
                <span className="row">
                  <button className="btn sm" disabled={a.busy} onClick={() => act(() => api(`/schools/${schoolId}/members/${m.user_id}/role`, { body: { role: m.role === "admin" ? "teacher" : "admin" } }))}>
                    {m.role === "admin" ? "Retirer l'administration" : "Nommer administrateur"}
                  </button>
                  <button className="btn sm danger" disabled={a.busy} onClick={() => window.confirm(`Retirer ${m.full_name} de l'établissement ? Ses classes restent rattachées.`) && act(() => api(`/schools/${schoolId}/members/${m.user_id}`, { method: "DELETE" }))}>Retirer</button>
                </span>
              )}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function JoinOrRequest({ onDone }: { onDone: () => void }) {
  const [code, setCode] = useState("");
  const [form, setForm] = useState({ name: "", city: "", region: "", contact_phone: "", message: "" });
  const [ok, setOk] = useState<string | null>(null);
  const a = useAction();
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setForm({ ...form, [k]: e.target.value });
  return (
    <div className="stack">
      <ErrorBox message={a.error} />
      {ok && <Notice kind="success">{ok}</Notice>}
      <form className="card stack" onSubmit={(e) => { e.preventDefault(); a.run(async () => { setOk((await api<{ detail: string }>("/schools/join", { body: { code } })).detail); setCode(""); onDone(); }); }}>
        <h2>Rejoindre mon établissement</h2>
        <Field label="Code de l'établissement" hint="Donné par l'administrateur de ton établissement sur Edu-CI.">
          {(id) => <input id={id} required minLength={4} maxLength={12} value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} style={{ maxWidth: 200 }} />}
        </Field>
        <div><button className="btn primary" disabled={a.busy}>Demander à rejoindre</button></div>
      </form>
      <form className="card stack" onSubmit={(e) => { e.preventDefault(); a.run(async () => { setOk((await api<{ detail: string }>("/schools/requests", { body: form })).detail); setForm({ name: "", city: "", region: "", contact_phone: "", message: "" }); onDone(); }); }}>
        <h2>Inscrire mon établissement</h2>
        <p className="muted small">Ton établissement n&apos;est pas encore sur Edu-CI ? L&apos;équipe vérifie chaque demande (un appel est possible) avant de l&apos;activer. Tu en deviens ensuite l&apos;administrateur.</p>
        <Field label="Nom de l'établissement">{(id) => <input id={id} required minLength={3} maxLength={160} value={form.name} onChange={set("name")} placeholder="Lycée moderne de …" />}</Field>
        <div className="grid cols-2">
          <Field label="Ville">{(id) => <input id={id} required minLength={2} maxLength={80} value={form.city} onChange={set("city")} />}</Field>
          <Field label="Région (facultatif)">{(id) => <input id={id} maxLength={80} value={form.region} onChange={set("region")} />}</Field>
        </div>
        <Field label="Téléphone de l'établissement" hint="Pour la vérification.">{(id) => <input id={id} type="tel" maxLength={40} value={form.contact_phone} onChange={set("contact_phone")} />}</Field>
        <Field label="Ta fonction et un mot pour l'équipe (facultatif)">{(id) => <textarea id={id} rows={3} maxLength={2000} value={form.message} onChange={set("message")} />}</Field>
        <div><button className="btn primary" disabled={a.busy}>Envoyer la demande</button></div>
      </form>
    </div>
  );
}

export default function SchoolPage() {
  const { user } = useAuth();
  const { data, error, loading, reload } = useApi<any[]>(user?.role === "teacher" ? "/schools/mine" : null);
  if (user && user.role !== "teacher") return <Empty>Page réservée aux enseignants.</Empty>;
  const managed = (data ?? []).filter((s) => s.my_role === "admin" && s.my_status === "active" && s.status === "active");
  return (
    <>
      <PageHead title="Mon établissement" subtitle="Rattache-toi à ton établissement et à ses classes. Les élèves rejoignent toujours une classe avec son code." />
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
              {data.some((s) => s.status === "refused" && s.decision_note) && (
                <p className="small">Motif du refus : {data.find((s) => s.status === "refused")?.decision_note}</p>
              )}
            </section>
          )}
          {managed.map((s) => (
            <section key={s.id} className="stack">
              <h2 style={{ marginBottom: 0 }}>Gérer : {s.name}</h2>
              <Manage schoolId={s.id} />
            </section>
          ))}
          <JoinOrRequest onDone={reload} />
        </div>
      )}
    </>
  );
}
