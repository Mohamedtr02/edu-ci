"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import PublicShell from "@/components/PublicShell";
import { ErrorBox, Loading, Notice } from "@/components/ui";
import { api, errorText } from "@/lib/api";
import { useAuth } from "@/lib/auth";

function Verify() {
  const token = useSearchParams().get("token") ?? "";
  const { user, refresh } = useAuth();
  const [state, setState] = useState<{ ok?: string; error?: string }>({});
  const started = useRef(false);

  useEffect(() => {
    // Une seule tentative (le lien ne sert qu'une fois, même si React relance l'effet en développement).
    if (started.current) return;
    started.current = true;
    if (!token) return setState({ error: "Lien incomplet : ouvre le lien reçu par e-mail en entier." });
    api<{ detail: string; email: string }>("/auth/verify-email", { body: { token } })
      .then((r) => {
        setState({ ok: `${r.detail} (${r.email})` });
        refresh();
      })
      .catch((e) => setState({ error: errorText(e) }));
  }, [token, refresh]);

  return (
    <div className="card stack auth-box">
      <h1>Confirmation de l&apos;adresse</h1>
      {!state.ok && !state.error && <Loading label="Vérification du lien…" />}
      {state.ok && <Notice kind="success">{state.ok}</Notice>}
      <ErrorBox message={state.error ?? null} />
      {state.error && <p className="muted small">Connecte-toi : le bandeau en haut de page permet de recevoir un nouveau lien.</p>}
      <Link className="btn primary" href={user ? "/dashboard" : "/login"}>{user ? "Aller à mon espace" : "Se connecter"}</Link>
    </div>
  );
}

export default function VerifyEmailPage() {
  return (
    <PublicShell>
      <Suspense>
        <Verify />
      </Suspense>
    </PublicShell>
  );
}
