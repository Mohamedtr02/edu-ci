"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import PublicShell from "@/components/PublicShell";
import { ErrorBox, Field } from "@/components/ui";
import { errorText } from "@/lib/api";
import { useAuth } from "@/lib/auth";

function LoginForm() {
  const { login } = useAuth();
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
      await login(email, password);
      const next = params.get("next");
      router.replace(next && next.startsWith("/") && !next.startsWith("//") ? next : "/dashboard");
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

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
