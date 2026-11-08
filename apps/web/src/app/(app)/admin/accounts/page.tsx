"use client";
import { useEffect, useState } from "react";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, Notice, PageHead, Tabs } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction, useApi } from "@/lib/hooks";

const ROLE: Record<string, string> = { student: "Élève", parent: "Parent", teacher: "Enseignant", school_admin: "Administrateur d'établissement", admin: "Super administrateur" };
const ACTION: Record<string, string> = {
  "account.suspended": "Compte suspendu",
  "account.reactivated": "Compte réactivé",
  "account.role_changed": "Profil modifié",
  "account.deletion_scheduled": "Suppression programmée (administration)",
  "account.purged_now": "Effacement immédiat (administration)",
  "account.deletion_requested": "Suppression demandée par l'utilisateur",
  "account.deletion_cancelled": "Suppression annulée",
  "account.deleted": "Compte effacé",
  "account.anonymized": "Compte anonymisé",
  "account.email_change_sent": "Lien de nouvelle adresse envoyé",
  "link.removal_requested": "Demande de retrait d'un parent",
  "link.removed_by_admin": "Parent retiré par l'assistance",
  "link.removal_refused": "Demande de retrait refusée",
  "link.removed_by_parent": "Le parent a retiré son accès",
  "child.created": "Compte enfant créé",
  "child.password_reset": "Mot de passe enfant changé par le parent",
  "school.requested": "Établissement demandé",
  "school.approved": "Établissement activé",
  "school.refused": "Établissement refusé",
  "school.suspended": "Établissement suspendu",
  "school.reactivated": "Établissement réactivé",
  "school.trashed": "Établissement mis à la corbeille",
  "school.restored": "Établissement restauré",
  "school.purged": "Établissement effacé (classes conservées)",
  "school.admin_added": "Administrateur d'établissement nommé",
  "school.member_approved": "Enseignant accepté dans l'établissement",
  "school.member_removed": "Enseignant retiré de l'établissement",
  "school.member_role": "Rôle dans l'établissement modifié",
  "school.code_regenerated": "Nouveau code d'établissement",
  "school.students_created": "Comptes élèves créés par l'établissement",
  "school.student_moved": "Élève changé de classe",
  "school.student_password_reset": "Mot de passe élève changé par l'établissement",
  "school.parent_code_created": "Code parent créé",
  "link.created_by_school_code": "Parent associé avec un code de l'établissement",
  "class.created_by_school": "Classe créée par l'établissement",
  "class.owner_changed": "Professeur principal changé",
  "parental.updated": "Autorisations parentales modifiées",
  "support.answered": "Réponse de l'assistance envoyée",
  "class.trashed": "Classe mise à la corbeille",
  "class.restored": "Classe restaurée",
  "class.purged": "Classe effacée",
  "class.school_requested": "Rattachement de classe demandé",
  "class.school_approved": "Classe rattachée à l'établissement",
  "class.school_detached": "Classe détachée de l'établissement",
  "mfa.enabled": "Double authentification activée",
  "mfa.disabled": "Double authentification désactivée",
  "mfa.reset_by_admin": "Double authentification réinitialisée (administration)",
  "mfa.recovery_code_used": "Code de secours utilisé",
  "mfa.recovery_regenerated": "Nouveaux codes de secours",
};
const date = (iso: string | null) => (iso ? new Date(iso).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" }) : "");

function StatusBadge({ status }: { status: string }) {
  if (status === "active") return <Badge kind="ok">Actif</Badge>;
  if (status === "suspended") return <Badge kind="bad">Suspendu</Badge>;
  return <Badge kind="warn">Suppression programmée</Badge>;
}

/** Fiche d'un compte : dépendances, historique, actions avec motif obligatoire. */
function AccountPanel({ id, onClose, onChanged }: { id: number; onClose: () => void; onChanged: () => void }) {
  const { data: u, error, reload } = useApi<any>(`/admin/accounts/${id}`);
  const [mode, setMode] = useState<"" | "suspend" | "reactivate" | "delete" | "purge-now" | "email" | "reset-2fa">("");
  const [reason, setReason] = useState("");
  const [confirm, setConfirm] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [ok, setOk] = useState<string | null>(null);
  const a = useAction();
  const ident = u ? u.email ?? u.username ?? String(u.id) : "";

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const body: Record<string, unknown> = { reason };
    if (mode === "delete" || mode === "purge-now") body.confirm = confirm;
    if (mode === "email") body.new_email = newEmail;
    const done = await a.run(async () => {
      const r = await api<any>(`/admin/accounts/${id}/${mode}`, { body });
      setOk(r.detail ?? "Enregistré.");
      return true;
    });
    if (done && mode === "purge-now") {
      onChanged();
      onClose();
      return;
    }
    if (done) {
      setMode("");
      setReason("");
      setConfirm("");
      setNewEmail("");
      await reload();
      onChanged();
    }
  }

  return (
    <Modal title={u ? u.full_name : "Compte"} onClose={onClose}>
      <ErrorBox message={error ?? a.error} />
      {!u ? <Loading /> : (
        <div className="stack">
          <div>
            <div className="muted">{u.email ?? <>Identifiant : {u.username}</>}</div>
            <div className="small">{ROLE[u.role]} · créé le {date(u.created_at)} · <StatusBadge status={u.status} />{u.mfa_enabled && <> · <Badge kind="ok">Double authentification</Badge></>}</div>
            {u.status_reason && <div className="small">Motif : {u.status_reason}</div>}
            {u.deletion_scheduled_at && <div className="small">Suppression définitive le {date(u.deletion_scheduled_at)}</div>}
          </div>
          {ok && <Notice kind="success">{ok}</Notice>}
          <section>
            <h3>Rattachements</h3>
            <ul className="small">
              {u.dependencies.links.map((l: any) => (
                <li key={l.id}>{u.role === "parent" ? "Enfant" : "Parent"} : {l.name} ({l.status === "accepted" ? "associé" : "en attente"}{l.managed ? ", compte créé par ce parent" : ""})</li>
              ))}
              {u.dependencies.classes_joined > 0 && <li>Membre de {u.dependencies.classes_joined} classe(s)</li>}
              {u.dependencies.classes_created > 0 && <li>{u.dependencies.classes_created} classe(s) créée(s)</li>}
              {u.dependencies.classes_taught > 0 && <li>Enseigne dans {u.dependencies.classes_taught} classe(s)</li>}
              {u.dependencies.assignments > 0 && <li>{u.dependencies.assignments} devoir(s) donné(s)</li>}
              {u.dependencies.own_lessons > 0 && <li>{u.dependencies.own_lessons} leçon(s) personnelle(s)</li>}
              {u.dependencies.evaluations > 0 && <li>{u.dependencies.evaluations} évaluation(s)</li>}
            </ul>
            {u.dependencies.warnings.map((w: string) => <Notice key={w}>{w}</Notice>)}
          </section>
          {!mode && (
            <div className="row" style={{ flexWrap: "wrap" }}>
              {u.status === "active" ? <button className="btn sm" onClick={() => setMode("suspend")}>Suspendre</button> : (
                <button className="btn sm primary" onClick={() => setMode("reactivate")}>{u.status === "deletion_scheduled" ? "Annuler la suppression" : "Réactiver"}</button>
              )}
              {u.status !== "deletion_scheduled" && <button className="btn sm danger" onClick={() => setMode("delete")}>Supprimer…</button>}
              {u.status === "deletion_scheduled" && <button className="btn sm danger" onClick={() => setMode("purge-now")}>Effacer définitivement maintenant…</button>}
              <button className="btn sm" onClick={() => setMode("email")}>Nouvelle adresse e-mail…</button>
              {u.mfa_enabled && <button className="btn sm" onClick={() => setMode("reset-2fa")}>Réinitialiser la double authentification…</button>}
            </div>
          )}
          {mode && (
            <form className="stack" onSubmit={submit}>
              {mode === "delete" && (
                <Notice kind="error">
                  Le compte est bloqué tout de suite et supprimé dans {u.deletion_days} jours (récupérable d&apos;ici là). Élèves et parents sont effacés ; enseignants et administrateurs sont anonymisés.
                </Notice>
              )}
              {mode === "purge-now" && (
                <Notice kind="error">
                  Effacement immédiat et <strong>irréversible</strong>, sans attendre le délai de {u.deletion_days} jours. Élève ou parent : le compte et ses
                  données sont effacés. Enseignant ou administrateur : le compte est anonymisé, ses classes, devoirs et cours restent.
                </Notice>
              )}
              {mode === "reset-2fa" && (
                <p className="muted small">Téléphone et codes de secours perdus : vérifie d&apos;abord l&apos;identité de la personne. Elle pourra ensuite se connecter avec son seul mot de passe et réactiver la protection.</p>
              )}
              {mode === "email" && (
                <>
                  <p className="muted small">À utiliser seulement après avoir vérifié l&apos;identité de la personne. Un lien est envoyé à la nouvelle adresse : elle ne remplace l&apos;ancienne qu&apos;une fois ce lien ouvert.</p>
                  <Field label="Nouvelle adresse">{(fid) => <input id={fid} type="email" required value={newEmail} onChange={(e) => setNewEmail(e.target.value)} />}</Field>
                </>
              )}
              <Field label="Motif (enregistré dans le journal)">{(fid) => <textarea id={fid} required minLength={5} maxLength={500} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
              {(mode === "delete" || mode === "purge-now") && (
                <Field label={`Pour confirmer, saisis : ${ident}`}>{(fid) => <input id={fid} required value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" />}</Field>
              )}
              <div className="row">
                <button className={`btn ${mode === "delete" || mode === "purge-now" ? "danger" : "primary"}`} disabled={a.busy}>{mode === "purge-now" ? "Effacer définitivement" : "Confirmer"}</button>
                <button type="button" className="btn" onClick={() => setMode("")}>Annuler</button>
              </div>
            </form>
          )}
          {u.history.length > 0 && (
            <section>
              <h3>Historique</h3>
              <ul className="small">
                {u.history.map((h: any) => <li key={h.id}>{date(h.created_at)} — {ACTION[h.action] ?? h.action}{h.reason && ` : ${h.reason}`}</li>)}
              </ul>
            </section>
          )}
        </div>
      )}
    </Modal>
  );
}

function Users() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [role, setRole] = useState("");
  const [scope, setScope] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const { data, error, loading, reload } = useApi<any[]>("/admin/accounts", { q: q || undefined, status: status || undefined, role: role || undefined, scope: scope || undefined });
  useEffect(() => {
    const u = new URLSearchParams(window.location.search).get("u");
    if (u) setOpen(Number(u));
  }, []);
  return (
    <section className="card">
      <div className="row" style={{ flexWrap: "wrap" }}>
        <input aria-label="Rechercher" placeholder="Nom, e-mail ou identifiant" value={q} onChange={(e) => setQ(e.target.value)} style={{ flex: 1, minWidth: 180 }} />
        <select aria-label="Statut" value={status} onChange={(e) => setStatus(e.target.value)} style={{ width: "auto" }}>
          <option value="">Tous</option>
          <option value="suspended">Suspendus</option>
          <option value="deletion_scheduled">Suppression programmée</option>
        </select>
        <select aria-label="Profil" value={role} onChange={(e) => setRole(e.target.value)} style={{ width: "auto" }}>
          <option value="">Tous les profils</option>
          {Object.entries(ROLE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <label className="row small" style={{ gap: "0.35rem" }}>
          <input type="checkbox" checked={scope === "independent"} onChange={(e) => setScope(e.target.checked ? "independent" : "")} style={{ width: "auto" }} />
          Indépendants (sans établissement)
        </label>
      </div>
      <ErrorBox message={error} onRetry={reload} />
      {loading && !data ? <Loading /> : data && data.length === 0 ? <Empty>Aucun compte.</Empty> : (
        <div className="table-wrap mt">
          <table>
            <thead><tr><th>Nom</th><th>E-mail / identifiant</th><th>Profil</th><th>Statut</th><th /></tr></thead>
            <tbody>
              {data?.map((u) => (
                <tr key={u.id}>
                  <td>{u.full_name}</td>
                  <td>{u.email ?? u.username} {u.email && !u.email_verified && <Badge kind="warn">non vérifiée</Badge>}</td>
                  <td>{ROLE[u.role]}</td>
                  <td><StatusBadge status={u.status} /></td>
                  <td><button className="btn sm" onClick={() => setOpen(u.id)}>Ouvrir</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {open !== null && <AccountPanel id={open} onClose={() => setOpen(null)} onChanged={reload} />}
    </section>
  );
}

function Requests() {
  const [status, setStatus] = useState("pending");
  const { data, error, loading, reload } = useApi<any[]>("/admin/link-requests", { status });
  const [current, setCurrent] = useState<any | null>(null);
  const [note, setNote] = useState("");
  const [notifyParent, setNotifyParent] = useState(false);
  const a = useAction();
  async function decide(approve: boolean) {
    const done = await a.run(async () => {
      await api(`/admin/link-requests/${current.id}/decide`, { body: { approve, note, notify_parent: notifyParent } });
      return true;
    });
    if (done) {
      setCurrent(null);
      setNote("");
      setNotifyParent(false);
      reload();
    }
  }
  return (
    <section className="card">
      <p className="muted small">
        Procédure : vérifier l&apos;identité de l&apos;élève, contacter le parent par un canal fiable, puis décider. Une demande <strong>confidentielle</strong> (danger signalé) se traite sans contacter le parent : la protection de l&apos;enfant prime.
      </p>
      <select aria-label="Statut" value={status} onChange={(e) => setStatus(e.target.value)} style={{ width: "auto" }}>
        <option value="pending">À traiter</option>
        <option value="all">Toutes</option>
      </select>
      <ErrorBox message={error} onRetry={reload} />
      {loading && !data ? <Loading /> : data && data.length === 0 ? <Empty>Aucune demande.</Empty> : (
        <ul className="list mt">
          {data?.map((r) => (
            <li key={r.id} className="stack">
              <div className="row between">
                <div>
                  {r.confidential && <Badge kind="bad">Confidentielle</Badge>} <strong>{r.student}</strong> demande le retrait de <strong>{r.parent || "(parent supprimé)"}</strong>
                  <div className="muted small">{date(r.created_at)}{r.status !== "pending" && ` · ${r.status === "approved" ? "acceptée" : "refusée"} le ${date(r.decided_at)}`}</div>
                </div>
                {r.status === "pending" && <button className="btn sm primary" onClick={() => setCurrent(r)}>Traiter</button>}
              </div>
              <blockquote className="small" style={{ margin: 0 }}>{r.reason}</blockquote>
              {r.decision_note && <div className="small">Décision : {r.decision_note}</div>}
            </li>
          ))}
        </ul>
      )}
      {current && (
        <Modal title="Décision" onClose={() => setCurrent(null)}>
          <div className="stack">
            <ErrorBox message={a.error} />
            {current.confidential && <Notice kind="error">Demande confidentielle : le parent ne doit être ni contacté ni prévenu.</Notice>}
            <Field label="Note de décision (envoyée à l'élève, gardée dans le journal)">
              {(fid) => <textarea id={fid} required minLength={5} rows={4} value={note} onChange={(e) => setNote(e.target.value)} />}
            </Field>
            {!current.confidential && (
              <label className="row" style={{ gap: "0.5rem" }}>
                <input type="checkbox" checked={notifyParent} onChange={(e) => setNotifyParent(e.target.checked)} style={{ width: "auto" }} />
                Prévenir le parent en cas de retrait
              </label>
            )}
            <div className="row">
              <button className="btn danger" disabled={a.busy || note.trim().length < 5} onClick={() => decide(true)}>Retirer le parent</button>
              <button className="btn" disabled={a.busy || note.trim().length < 5} onClick={() => decide(false)}>Refuser la demande</button>
            </div>
          </div>
        </Modal>
      )}
    </section>
  );
}

function Journal() {
  const { data, error, loading, reload } = useApi<any[]>("/admin/audit", { limit: 200 });
  if (loading && !data) return <Loading />;
  return (
    <section className="card">
      <ErrorBox message={error} onRetry={reload} />
      {data && data.length === 0 ? <Empty>Journal vide.</Empty> : (
        <div className="table-wrap">
          <table>
            <thead><tr><th>Date</th><th>Action</th><th>Compte</th><th>Par</th><th>Motif</th></tr></thead>
            <tbody>
              {data?.map((a) => (
                <tr key={a.id}>
                  <td className="small">{date(a.created_at)}</td>
                  <td>{ACTION[a.action] ?? a.action}</td>
                  <td className="small">{a.target_label}</td>
                  <td className="small">{a.actor}</td>
                  <td className="small">{a.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export default function AccountsAdminPage() {
  const { user } = useAuth();
  const [tab, setTab] = useState<"users" | "requests" | "journal">("users");
  if (user && user.role !== "admin") return <Empty>Page réservée aux administrateurs.</Empty>;
  return (
    <>
      <PageHead title="Comptes & demandes" subtitle="Suspension, suppression différée, retrait d'un parent, journal des opérations sensibles." />
      <Tabs
        tabs={[{ id: "users", label: "Utilisateurs" }, { id: "requests", label: "Demandes de retrait" }, { id: "journal", label: "Journal" }]}
        value={tab}
        onChange={setTab}
      />
      <div className="mt">
        {tab === "users" && <Users />}
        {tab === "requests" && <Requests />}
        {tab === "journal" && <Journal />}
      </div>
    </>
  );
}
