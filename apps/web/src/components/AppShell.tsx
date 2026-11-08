"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useChild } from "@/lib/child";
import { ROLE_LABEL } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { Role, Subject } from "@/lib/types";
import { Loading } from "./ui";

const NAV: Record<Role, { href: string; label: string }[]> = {
  student: [
    { href: "/dashboard", label: "Tableau de bord" },
    { href: "/courses", label: "Cours" },
    { href: "/tutor", label: "Tuteur IA" },
    { href: "/planning", label: "Planning" },
    { href: "/assignments", label: "Devoirs" },
    { href: "/mock-exams", label: "Évaluations" },
    { href: "/exams", label: "Examens officiels" },
    { href: "/progress", label: "Progression" },
    { href: "/classes", label: "Ma classe" },
    { href: "/family", label: "Parents" },
  ],
  parent: [
    { href: "/dashboard", label: "Tableau de bord" },
    { href: "/planning", label: "Planning & contraintes" },
    { href: "/assignments", label: "Devoirs" },
    { href: "/progress", label: "Résultats" },
    { href: "/exams", label: "Examens officiels" },
    { href: "/family", label: "Mes enfants" },
  ],
  teacher: [
    { href: "/dashboard", label: "Tableau de bord" },
    { href: "/classes", label: "Classes" },
    { href: "/school", label: "Mon établissement" },
    { href: "/assignments", label: "Devoirs" },
    { href: "/library", label: "Bibliothèque & éditeur" },
    { href: "/bank", label: "Banque d'exercices" },
    { href: "/mock-exams", label: "Évaluations" },
    { href: "/courses", label: "Catalogue" },
    { href: "/exams", label: "Examens officiels" },
  ],
  school_admin: [
    { href: "/school", label: "Mon établissement" },
    { href: "/classes", label: "Classes" },
    { href: "/exams", label: "Examens officiels" },
  ],
  admin: [
    { href: "/dashboard", label: "Administration" },
    { href: "/admin/accounts", label: "Comptes & demandes" },
    { href: "/admin/schools", label: "Établissements" },
    { href: "/admin/support", label: "Assistance" },
    { href: "/admin/backups", label: "Sauvegardes" },
    { href: "/library", label: "Bibliothèque & éditeur LaTeX" },
    { href: "/bank", label: "Banque d'exercices & indices" },
    { href: "/admin/documents", label: "Documents pédagogiques" },
    { href: "/admin/ai", label: "Intelligence artificielle" },
    { href: "/courses", label: "Catalogue & validation" },
    { href: "/exams", label: "Calendrier officiel" },
  ],
};

export default function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading, logout } = useAuth();
  const { children: kids, childId, setChildId } = useChild();
  const pathname = usePathname();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [unread, setUnread] = useState(0);
  const subjects = useApi<Subject[]>(user?.role === "teacher" ? "/subjects" : null);
  const mySubject = subjects.data?.find((s) => s.id === user?.subject_id)?.name;
  // Autorisations parentales : l'état est revérifié à chaque page ; hors règles, seules quelques pages restent ouvertes.
  const parental = useApi<{ allowed: boolean; reason: string | null }>(user?.role === "student" ? "/parental/status" : null, { p: pathname });
  const blocked = user?.role === "student" && parental.data && !parental.data.allowed && !["/family", "/account", "/notifications"].includes(pathname);

  useEffect(() => {
    if (!loading && !user) router.replace(`/login?next=${encodeURIComponent(pathname)}`);
  }, [loading, user, router, pathname]);

  useEffect(() => setOpen(false), [pathname]);

  useEffect(() => {
    if (!user) return;
    let alive = true;
    const poll = () =>
      api<{ count: number }>("/notifications/unread-count")
        .then((r) => alive && setUnread(r.count))
        .catch(() => {});
    poll();
    const t = setInterval(poll, 60_000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [user, pathname]);

  if (loading || !user) {
    return (
      <div className="main">
        <Loading />
      </div>
    );
  }

  const items = NAV[user.role];
  const mustVerify = !!user.email && !user.email_verified;
  const mfaBanner = user.role === "admin" && !user.mfa_enabled && (
    <div className="alert" role="status" style={{ marginBottom: "1rem" }}>
      <strong>Double authentification obligatoire.</strong> Active-la dans <Link href="/account">Mon compte</Link> pour utiliser l&apos;administration.
    </div>
  );
  return (
    <div className="shell">
      <div className="topbar">
        <Link href="/dashboard" className="brand" style={{ margin: 0 }}>
          <span className="brand-mark">E</span> Edu-CI
        </Link>
        <div className="row">
          <Link href="/notifications" className="btn sm" aria-label={`Notifications, ${unread} non lues`}>
            🔔 {unread > 0 && <span className="dot">{unread}</span>}
          </Link>
          <button className="btn sm" onClick={() => setOpen(true)} aria-label="Ouvrir le menu">
            ☰
          </button>
        </div>
      </div>
      {open && <div className="scrim" onClick={() => setOpen(false)} />}
      <aside className={`sidebar ${open ? "open" : ""}`} aria-label="Navigation">
        <Link href="/dashboard" className="brand">
          <span className="brand-mark">E</span> Edu-CI
        </Link>
        <nav className="nav">
          {items.map((i) => (
            <Link key={i.href} href={i.href} aria-current={pathname === i.href || (i.href !== "/dashboard" && pathname.startsWith(i.href + "/")) ? "page" : undefined}>
              {i.label}
            </Link>
          ))}
          <Link href="/notifications" aria-current={pathname === "/notifications" ? "page" : undefined}>
            Notifications {unread > 0 && <span className="dot">{unread}</span>}
          </Link>
        </nav>
        <div className="sidebar-foot stack tight">
          {user.role === "parent" && kids.length > 0 && (
            <label className="field small">
              Enfant suivi
              <select value={childId ?? ""} onChange={(e) => setChildId(Number(e.target.value))}>
                {kids.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          <div>
            <strong>{user.full_name}</strong>
            <div className="muted small">{ROLE_LABEL[user.role]}{mySubject && ` · ${mySubject}`}</div>
          </div>
          <Link className="btn sm" href="/account">Mon compte</Link>
          <button
            className="btn sm"
            onClick={async () => {
              await logout();
              router.replace("/");
            }}
          >
            Se déconnecter
          </button>
        </div>
      </aside>
      <main className="main" id="contenu">
        {mfaBanner}
        {mustVerify && pathname !== "/account" ? (
          <VerifyScreen email={user.email ?? ""} />
        ) : blocked ? (
          <div className="card stack" role="alert" style={{ maxWidth: 560 }}>
            <h1>Pause 🌙</h1>
            <p>{parental.data?.reason}</p>
            <p className="muted small">
              Ces règles ont été fixées par tes parents. Tu les retrouves dans <Link href="/family">Parents</Link>, où tu peux aussi leur écrire ou
              contacter l&apos;assistance si besoin.
            </p>
          </div>
        ) : children}
      </main>
    </div>
  );
}

/** Adresse pas encore confirmée : la plateforme reste fermée jusqu'à l'ouverture du lien reçu. */
function VerifyScreen({ email }: { email: string }) {
  const { refresh } = useAuth();
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Lien ouvert dans un autre onglet : on revérifie dès le retour sur celui-ci.
  useEffect(() => {
    const onVisible = () => document.visibilityState === "visible" && refresh();
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [refresh]);
  return (
    <div className="card stack" role="status" style={{ maxWidth: 560 }}>
      <h1>Confirme ton adresse e-mail</h1>
      <p>
        Nous avons envoyé un lien à <strong>{email}</strong>. Ouvre-le pour accéder à Edu-CI. Pense à regarder dans les courriers indésirables ;
        le lien est valable 48 heures.
      </p>
      <div className="row" style={{ flexWrap: "wrap" }}>
      {msg ? (
        <span>{msg}</span>
      ) : (
        <button
          className="btn sm"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            try {
              setMsg((await api<{ detail: string }>("/auth/resend-verification", { method: "POST" })).detail);
            } catch (e) {
              setMsg(errorText(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          {busy ? "Envoi…" : "Renvoyer l'e-mail"}
        </button>
      )}
        <button className="btn sm" onClick={() => refresh()}>J&apos;ai confirmé mon adresse</button>
        <Link className="btn sm" href="/account">Changer d&apos;adresse</Link>
      </div>
      <p className="muted small">Rien reçu après quelques minutes ? Écris à l&apos;<Link href="/assistance">assistance</Link>.</p>
    </div>
  );
}
