"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import PublicShell from "@/components/PublicShell";
import { ErrorBox, Field } from "@/components/ui";
import { errorText } from "@/lib/api";
import { useAuth } from "@/lib/auth";

function LoginForm() {
  const { login, loginMfa } = useAuth();
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const router = useRouter();
  const params = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mfaToken) {
        await loginMfa(mfaToken, code);
      } else {
        const res = await login(email, password);
        if ("mfa_token" in res) {
          setMfaToken(res.mfa_token);
          setBusy(false);
          return;
        }
      }
      const next = params.get("next");
      router.replace(next && next.startsWith("/") && !next.startsWith("//") ? next : "/dashboard");
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  if (mfaToken)
    return (
      <form className="card stack auth-box" onSubmit={submit}>
        <h1>Code de vérification</h1>
        <p className="muted">Ouvre ton application d&apos;authentification et saisis le code à 6 chiffres affiché pour Edu-CI. Sans ton téléphone, utilise un de tes codes de secours.</p>
        <ErrorBox message={error} />
        <Field label="Code">{(id) => <input id={id} autoFocus inputMode="text" autoComplete="one-time-code" required minLength={6} maxLength={20} value={code} onChange={(e) => setCode(e.target.value)} />}</Field>
        <button className="btn primary" disabled={busy}>{busy ? "Vérification…" : "Valider"}</button>
        <button type="button" className="btn ghost" onClick={() => { setMfaToken(null); setCode(""); setError(null); }}>Retour</button>
      </form>
    );

  return (
    <form className="card stack auth-box" onSubmit={submit}>
      <h1>Connexion</h1>
      <ErrorBox message={error} />
      <Field label="Adresse e-mail ou identifiant" hint="Compte enfant créé par un parent : utilise ton identifiant (ex. aya.4821).">{(id) => <input id={id} type="text" autoComplete="username" autoCapitalize="none" required value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
      <Field label="Mot de passe">{(id) => <input id={id} type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>
      <p className="small" style={{ margin: 0 }}>
        <Link href="/mot-de-passe-oublie">Mot de passe oublié ?</Link>
      </p>
      <button className="btn primary" disabled={busy}>{busy ? "Connexion…" : "Se connecter"}</button>
      <p className="muted small center">
        Pas encore de compte ? <Link href="/register">Créer un compte</Link>
      </p>
    </form>
  );
}

export default function LoginPage() {
  return (
    <PublicShell>
      <Suspense>
        <LoginForm />
      </Suspense>
    </PublicShell>
  );
}
