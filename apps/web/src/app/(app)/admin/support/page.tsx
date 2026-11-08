"use client";
import { useState } from "react";
import { Badge, Empty, ErrorBox, Field, Loading, Notice, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction, useApi } from "@/lib/hooks";

const STATUS: Record<string, [string, "ok" | "warn" | undefined]> = { open: ["À traiter", "warn"], answered: ["Répondu", "ok"], closed: ["Classé", undefined] };
const date = (s: string) => new Date(s).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" });

function Request({ r, onDone }: { r: any; onDone: () => void }) {
  const [reply, setReply] = useState("");
  const a = useAction();
  return (
    <li className="stack tight">
      <div className="row between" style={{ flexWrap: "wrap" }}>
        <span><strong>{r.topic}</strong> · {r.name} <span className="muted small">{r.email}{r.user_id && " · compte existant"}</span></span>
        <span className="row"><Badge kind={STATUS[r.status]?.[1]}>{STATUS[r.status]?.[0]}</Badge><span className="muted small">{date(r.created_at)}</span></span>
      </div>
      <blockquote style={{ margin: 0, whiteSpace: "pre-wrap" }}>{r.message}</blockquote>
      {r.reply && <div className="small"><strong>Réponse</strong> ({r.answered_by}, {date(r.answered_at)}) :<div style={{ whiteSpace: "pre-wrap" }}>{r.reply}</div></div>}
      <ErrorBox message={a.error} />
      {r.status !== "closed" && (
        <form className="stack tight" onSubmit={(e) => { e.preventDefault(); a.run(async () => { await api(`/admin/support/${r.id}/reply`, { body: { message: reply } }); setReply(""); onDone(); }); }}>
          <Field label={r.reply ? "Nouvelle réponse (envoyée par e-mail)" : "Réponse (envoyée par e-mail)"}>
            {(id) => <textarea id={id} rows={3} minLength={5} required value={reply} onChange={(e) => setReply(e.target.value)} />}
          </Field>
          <div className="row">
            <button className="btn sm primary" disabled={a.busy || reply.trim().length < 5}>Envoyer</button>
            <button type="button" className="btn sm" disabled={a.busy} onClick={() => a.run(async () => { await api(`/admin/support/${r.id}/status`, { method: "POST", query: { status: "closed" } }); onDone(); })}>Classer</button>
          </div>
        </form>
      )}
      {r.status === "closed" && <div><button className="btn sm" disabled={a.busy} onClick={() => a.run(async () => { await api(`/admin/support/${r.id}/status`, { method: "POST", query: { status: "open" } }); onDone(); })}>Rouvrir</button></div>}
    </li>
  );
}

export default function SupportAdminPage() {
  const { user } = useAuth();
  const [status, setStatus] = useState("open");
  const { data, error, loading, reload } = useApi<any[]>(user?.role === "admin" ? "/admin/support" : null, { status });
  if (user && user.role !== "admin") return <Empty>Page réservée aux super administrateurs.</Empty>;
  return (
    <>
      <PageHead title="Assistance" subtitle="Messages reçus par le formulaire d'assistance. La réponse part par e-mail à l'adresse indiquée." />
      <select aria-label="Filtrer" value={status} onChange={(e) => setStatus(e.target.value)} style={{ width: "auto" }}>
        <option value="open">À traiter</option>
        <option value="answered">Répondu</option>
        <option value="closed">Classé</option>
        <option value="all">Tout</option>
      </select>
      <Notice kind="info">Ne demande jamais de mot de passe par e-mail. Pour un compte enfant ou un parent à retirer, passe par « Comptes &amp; demandes ».</Notice>
      <ErrorBox message={error} onRetry={reload} />
      {loading && !data ? <Loading /> : data && data.length === 0 ? <Empty>Aucune demande.</Empty> : (
        <ul className="list card mt">{data?.map((r) => <Request key={r.id} r={r} onDone={reload} />)}</ul>
      )}
    </>
  );
}
