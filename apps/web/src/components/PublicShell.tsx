"use client";
import Link from "next/link";
import { useAuth } from "@/lib/auth";

export default function PublicShell({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  return (
    <div className="public" id="contenu">
      <header className="row between" style={{ padding: "0.5rem 0" }}>
        <Link href="/" className="brand" style={{ margin: 0 }}>
          <span className="brand-mark">E</span> Edu-CI
        </Link>
        <nav className="row">
          {user ? (
            <Link className="btn primary" href="/dashboard">Mon espace</Link>
          ) : (
            <>
              <Link className="btn" href="/login">Connexion</Link>
              <Link className="btn primary" href="/register">Créer un compte</Link>
            </>
          )}
        </nav>
      </header>
      {children}
      <footer className="row muted small" style={{ borderTop: "1px solid var(--line)", marginTop: "3rem", paddingTop: "1rem" }}>
        <span>© Edu-CI — version MVP</span>
        <Link href="/confidentialite">Confidentialité</Link>
        <Link href="/conditions">Conditions d&apos;utilisation</Link>
        <Link href="/assistance">Assistance</Link>
      </footer>
    </div>
  );
}
