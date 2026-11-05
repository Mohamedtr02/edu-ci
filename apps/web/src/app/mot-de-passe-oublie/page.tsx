"use client";
import Link from "next/link";
import { useState } from "react";
import PublicShell from "@/components/PublicShell";
import { ErrorBox, Field, Notice } from "@/components/ui";
import { api, errorText } from "@/lib/api";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ detail: string }>("/auth/forgot-password", { body: { email } });
      setSent(r.detail);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <PublicShell>
      <form className="card stack auth-box" onSubmit={submit}>
        <h1>Mot de passe oublié</h1>
        {sent ? (
          <>
            <Notice kind="success">{sent}</Notice>
            <p className="muted small">
              Le lien est valable une heure. Pense à regarder dans les courriers indésirables. Plus d&apos;accès à ton adresse e-mail ?{" "}
              <Link href="/assistance">Contacte l&apos;assistance</Link>.
            </p>
          </>
        ) : (
          <>
            <p className="muted">Saisis l&apos;adresse e-mail de ton compte : nous t&apos;envoyons un lien pour choisir un nouveau mot de passe.</p>
            <ErrorBox message={error} />
            <Field label="Adresse e-mail">{(id) => <input id={id} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
            <button className="btn primary" disabled={busy}>{busy ? "Envoi…" : "Recevoir le lien"}</button>
            <p className="muted small" style={{ margin: 0 }}>
              Compte enfant sans adresse e-mail (connexion par identifiant) ? Demande à ton parent : il peut changer ton mot de passe depuis
              son espace.
            </p>
          </>
        )}
        <p className="muted small center">
          <Link href="/login">Retour à la connexion</Link>
        </p>
      </form>
    </PublicShell>
  );
}
