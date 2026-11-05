"use client";
import { useState } from "react";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction, useApi } from "@/lib/hooks";

const STATUS: Record<string, [string, "ok" | "warn" | "bad" | undefined]> = {
  pending: ["À vérifier", "warn"],
  active: ["Actif", "ok"],
  refused: ["Refusé", "bad"],
  suspended: ["Suspendu", "bad"],
};

type Mode = "decide" | "suspend" | "reactivate" | "delete" | "restore" | "admins";

/** Action sur un établissement : motif obligatoire (journal d'audit), confirmation par le nom pour la suppression. */
function ActionModal({ school, mode, onClose, onDone }: { school: any; mode: Mode; onClose: () => void; onDone: () => void }) {
  const [text, setText] = useState("");
  const [confirm, setConfirm] = useState("");
  const [email, setEmail] = useState("");
  const a = useAction();
  const title = { decide: "Vérifier la demande", suspend: "Suspendre", reactivate: "Réactiver", delete: "Supprimer", restore: "Restaurer", admins: "Nommer un administrateur" }[mode];
  async function send(path: string, body: object) {
    const done = await a.run(async () => { await api(`/admin/schools/${school.id}/${path}`, { body }); return true; });
    if (done) { onDone(); onClose(); }
  }
  return (
    <Modal title={`${title} — ${school.name}`} onClose={onClose}>
      <div className="stack">
        <ErrorBox message={a.error} />
        {mode === "decide" && (
          <div className="small">
            <div>{school.city}{school.region && `, ${school.region}`} · téléphone : {school.contact_phone || "—"}</div>
            <div>
              Demandé par : {school.requested_by}{" "}
              <Badge>{school.requester_role === "school_admin" ? "Administrateur d'établissement" : "Enseignant"}</Badge>{" "}
              {school.requester_verified ? <Badge kind="ok">adresse confirmée</Badge> : <Badge kind="warn">adresse non confirmée</Badge>}
            </div>
            {school.message && <blockquote style={{ margin: "0.5rem 0" }}>{school.message}</blockquote>}
            <p className="muted">Vérifie que l&apos;établissement existe et que le demandeur y travaille (appel au numéro de l&apos;établissement, pas à celui du demandeur).</p>
          </div>
        )}
        {mode === "delete" && <p className="small">L&apos;établissement passe à la corbeille 30 jours (restaurable). Ses classes, enseignants et élèves ne sont jamais supprimés : à l&apos;effacement définitif, les classes redeviennent indépendantes.</p>}
        {mode === "admins" && <Field label="Adresse e-mail d'un compte enseignant ou administrateur d'établissement">{(id) => <input id={id} type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>}
        <Field label={mode === "decide" ? "Note (envoyée au demandeur)" : "Motif (journal d'audit)"}>{(id) => <textarea id={id} rows={3} minLength={5} required value={text} onChange={(e) => setText(e.target.value)} />}</Field>
        {mode === "delete" && <Field label={`Pour confirmer, saisis le nom : ${school.name}`}>{(id) => <input id={id} value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" />}</Field>}
        <div className="row">
          {mode === "decide" ? (
            <>
              <button className="btn primary" disabled={a.busy || text.trim().length < 5} onClick={() => send("decide", { approve: true, note: text })}>Activer</button>
              <button className="btn danger" disabled={a.busy || text.trim().length < 5} onClick={() => send("decide", { approve: false, note: text })}>Refuser</button>
            </>
          ) : (
            <button
              className={`btn ${mode === "delete" || mode === "suspend" ? "danger" : "primary"}`}
              disabled={a.busy || text.trim().length < 5}
              onClick={() => send(mode, mode === "delete" ? { reason: text, confirm } : mode === "admins" ? { reason: text, email } : { reason: text })}
            >
              Confirmer
            </button>
          )}
          <button className="btn" onClick={onClose}>Annuler</button>
        </div>
      </div>
    </Modal>
  );
}

export default function SchoolsAdminPage() {
  const { user } = useAuth();
  const [status, setStatus] = useState("");
  const { data, error, loading, reload } = useApi<any[]>(user?.role === "admin" ? "/admin/schools" : null, { status: status || undefined });
  const [action, setAction] = useState<{ school: any; mode: Mode } | null>(null);
  if (user && user.role !== "admin") return <Empty>Page réservée aux administrateurs.</Empty>;
  return (
    <>
      <PageHead title="Établissements" subtitle="Vérification des demandes, suspension, corbeille et administrateurs d'établissement." />
      <select aria-label="Filtrer" value={status} onChange={(e) => setStatus(e.target.value)} style={{ width: "auto" }}>
        <option value="">Tous</option>
        <option value="pending">À vérifier</option>
        <option value="active">Actifs</option>
        <option value="suspended">Suspendus</option>
        <option value="refused">Refusés</option>
        <option value="trash">Corbeille</option>
      </select>
      <ErrorBox message={error} onRetry={reload} />
      {loading && !data ? <Loading /> : data && data.length === 0 ? <Empty>Aucun établissement.</Empty> : (
        <div className="table-wrap card mt">
          <table>
            <thead><tr><th>Établissement</th><th>Statut</th><th>Membres</th><th>Classes</th><th /></tr></thead>
            <tbody>
              {data?.map((s) => (
                <tr key={s.id}>
                  <td><strong>{s.name}</strong><div className="muted small">{s.city} · {s.requested_by}</div></td>
                  <td>
                    {s.deleted_at ? <Badge kind="bad">Corbeille (effacé le {new Date(s.purge_at).toLocaleDateString("fr-FR")})</Badge> : <Badge kind={STATUS[s.status]?.[1]}>{STATUS[s.status]?.[0]}</Badge>}
                    {s.teacher_code && !s.deleted_at && <div className="small">Code : {s.teacher_code}</div>}
                  </td>
                  <td>{s.members}</td>
                  <td>{s.classes}</td>
                  <td>
                    <div className="row" style={{ flexWrap: "wrap" }}>
                      {s.deleted_at ? <button className="btn sm primary" onClick={() => setAction({ school: s, mode: "restore" })}>Restaurer</button> : (
                        <>
                          {s.status === "pending" && <button className="btn sm primary" onClick={() => setAction({ school: s, mode: "decide" })}>Vérifier</button>}
                          {s.status === "active" && <button className="btn sm" onClick={() => setAction({ school: s, mode: "suspend" })}>Suspendre</button>}
                          {s.status === "suspended" && <button className="btn sm primary" onClick={() => setAction({ school: s, mode: "reactivate" })}>Réactiver</button>}
                          {s.status === "active" && <button className="btn sm" onClick={() => setAction({ school: s, mode: "admins" })}>Administrateur…</button>}
                          <button className="btn sm danger" onClick={() => setAction({ school: s, mode: "delete" })}>Supprimer…</button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {action && <ActionModal school={action.school} mode={action.mode} onClose={() => setAction(null)} onDone={reload} />}
    </>
  );
}
