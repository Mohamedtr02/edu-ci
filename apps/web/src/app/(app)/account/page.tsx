"use client";
import { useState } from "react";
import { Badge, ErrorBox, Field, Notice, PageHead } from "@/components/ui";
import { api, errorText } from "@/lib/api";
import { useAuth } from "@/lib/auth";

function useAction() {
  const [busy, setBusy] = useState(false);
  const [ok, setOk] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function run(fn: () => Promise<string>) {
    setBusy(true);
    setOk(null);
    setError(null);
    try {
      setOk(await fn());
      return true;
    } catch (e) {
      setError(errorText(e));
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { busy, ok, error, run };
}

function PasswordForm() {
  const { refresh } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const a = useAction();
  return (
    <form
      className="card stack"
      onSubmit={async (e) => {
        e.preventDefault();
        const done = await a.run(async () => {
          if (next !== confirm) throw new Error("Les deux nouveaux mots de passe ne sont pas identiques.");
          await api("/auth/change-password", { body: { current_password: current, new_password: next } });
          return "Mot de passe modifié. Tes autres appareils ont été déconnectés.";
        });
        if (done) {
          setCurrent("");
          setNext("");
          setConfirm("");
          refresh();
        }
      }}
    >
      <h2>Mot de passe</h2>
      <ErrorBox message={a.error} />
      {a.ok && <Notice kind="success">{a.ok}</Notice>}
      <Field label="Mot de passe actuel">{(id) => <input id={id} type="password" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} />}</Field>
      <Field label="Nouveau mot de passe" hint="8 caractères au minimum.">
        {(id) => <input id={id} type="password" autoComplete="new-password" minLength={8} required value={next} onChange={(e) => setNext(e.target.value)} />}
      </Field>
      <Field label="Confirme le nouveau mot de passe">
        {(id) => <input id={id} type="password" autoComplete="new-password" minLength={8} required value={confirm} onChange={(e) => setConfirm(e.target.value)} />}
      </Field>
      <div><button className="btn primary" disabled={a.busy}>{a.busy ? "Enregistrement…" : "Changer le mot de passe"}</button></div>
    </form>
  );
}

function EmailForm() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const a = useAction();
  return (
    <form
      className="card stack"
      onSubmit={async (e) => {
        e.preventDefault();
        const done = await a.run(async () => (await api<{ detail: string }>("/auth/change-email", { body: { new_email: email, password } })).detail);
        if (done) setPassword("");
      }}
    >
      <h2>Changer d&apos;adresse e-mail</h2>
      <p className="muted small">Un lien de confirmation est envoyé à la nouvelle adresse. Ton adresse actuelle reste active tant qu&apos;il n&apos;est pas ouvert.</p>
      <ErrorBox message={a.error} />
      {a.ok && <Notice kind="success">{a.ok}</Notice>}
      <Field label="Nouvelle adresse e-mail">{(id) => <input id={id} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
      <Field label="Mot de passe" hint="Pour confirmer que c'est bien toi.">
        {(id) => <input id={id} type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />}
      </Field>
      <div><button className="btn primary" disabled={a.busy}>{a.busy ? "Envoi…" : "Envoyer le lien de confirmation"}</button></div>
    </form>
  );
}

export default function AccountPage() {
  const { user } = useAuth();
  if (!user) return null;
  return (
    <>
      <PageHead title="Mon compte" subtitle="Adresse e-mail et mot de passe." />
      <div className="card stack">
        <div className="row between">
          <div>
            <strong>{user.full_name}</strong>
            <div className="muted">{user.email}</div>
          </div>
          {user.email_verified ? <Badge kind="ok">Adresse confirmée</Badge> : <Badge kind="warn">Adresse à confirmer</Badge>}
        </div>
      </div>
      <PasswordForm />
      <EmailForm />
    </>
  );
}
