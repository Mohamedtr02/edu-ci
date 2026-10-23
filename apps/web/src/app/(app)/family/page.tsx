"use client";
import { useState } from "react";
import { Badge, Empty, ErrorBox, Field, Loading, Notice, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction, useApi } from "@/lib/hooks";

export default function FamilyPage() {
  const { user } = useAuth();
  const { data, error, loading, reload } = useApi<any[]>("/links");
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const { run, busy, error: actErr } = useAction();
  if (!user) return null;
  const parent = user.role === "parent";

  return (
    <>
      <PageHead title={parent ? "Mes enfants" : "Mes parents"} subtitle={parent ? "L'enfant doit accepter ta demande avant que tu voies ses données." : "Un parent ne voit ta progression qu'après ton accord. Tu peux retirer l'accès à tout moment."} />
      <ErrorBox message={error ?? actErr} onRetry={reload} />
      {parent && (
        <form className="card stack" onSubmit={(e) => { e.preventDefault(); run(async () => { const r = await api<{ detail: string }>("/links", { body: { student_email: email } }); setSent(r.detail); setEmail(""); await reload(); }); }}>
          <Field label="Adresse e-mail du compte élève">{(id) => <input id={id} type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
          <div><button className="btn primary" disabled={busy}>Envoyer la demande</button></div>
          {sent && <Notice kind="success">{sent}</Notice>}
        </form>
      )}
      <div className="mt">
        {loading && !data ? <Loading /> : data && data.length === 0 ? <Empty>{parent ? "Aucun enfant associé." : "Aucune demande reçue."}</Empty> : (
          <ul className="list card">
            {data?.map((l) => (
              <li key={l.id} className="row between">
                <div><strong>{l.name}</strong> {l.level && <span className="muted small">· {l.level}</span>} {l.status === "accepted" ? <Badge kind="ok">Associé</Badge> : <Badge kind="warn">En attente</Badge>}</div>
                <div className="row">
                  {!parent && l.status !== "accepted" && <button className="btn sm primary" disabled={busy} onClick={() => run(async () => { await api(`/links/${l.id}/accept`, { method: "POST" }); await reload(); })}>Accepter</button>}
                  <button className="btn sm danger" disabled={busy} onClick={() => window.confirm("Supprimer cette association ?") && run(async () => { await api(`/links/${l.id}`, { method: "DELETE" }); await reload(); })}>{!parent && l.status !== "accepted" ? "Refuser" : "Retirer"}</button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </>
  );
}
