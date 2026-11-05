"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import PublicShell from "@/components/PublicShell";
import { ErrorBox, Field, Notice } from "@/components/ui";
import { api, errorText } from "@/lib/api";

function ResetForm() {
  const token = useSearchParams().get("token") ?? "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (password !== confirm) return setError("Les deux mots de passe ne sont pas identiques.");
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ detail: string }>("/auth/reset-password", { body: { token, password } });
      setDone(r.detail);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  if (!token) {
    return (
      <div className="card stack auth-box">
        <h1>Lien incomplet</h1>
        <p className="muted">Ouvre le lien reçu par e-mail en entier, ou demande un nouveau lien.</p>
        <Link className="btn primary" href="/mot-de-passe-oublie">Demander un nouveau lien</Link>
      </div>
    );
  }
  return (
    <form className="card stack auth-box" onSubmit={submit}>
      <h1>Nouveau mot de passe</h1>
      {done ? (
        <>
          <Notice kind="success">{done}</Notice>
          <Link className="btn primary" href="/login">Se connecter</Link>
        </>
      ) : (
        <>
          <ErrorBox message={error} />
          {error?.includes("plus valable") && <Link href="/mot-de-passe-oublie">Demander un nouveau lien</Link>}
          <Field label="Nouveau mot de passe" hint="8 caractères au minimum.">
            {(id) => <input id={id} type="password" autoComplete="new-password" minLength={8} required value={password} onChange={(e) => setPassword(e.target.value)} />}
          </Field>
          <Field label="Confirme le mot de passe">
            {(id) => <input id={id} type="password" autoComplete="new-password" minLength={8} required value={confirm} onChange={(e) => setConfirm(e.target.value)} />}
          </Field>
          <p className="muted small">Tes autres appareils seront déconnectés.</p>
          <button className="btn primary" disabled={busy}>{busy ? "Enregistrement…" : "Enregistrer"}</button>
        </>
      )}
    </form>
  );
}

export default function ResetPasswordPage() {
  return (
    <PublicShell>
      <Suspense>
        <ResetForm />
      </Suspense>
    </PublicShell>
  );
}
