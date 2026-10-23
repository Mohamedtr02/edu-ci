"use client";
import Link from "next/link";
import { useEffect, useId, useRef } from "react";

export function PageHead({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: React.ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {subtitle && <p>{subtitle}</p>}
      </div>
      {actions && <div className="row">{actions}</div>}
    </div>
  );
}

export function Loading({ label = "Chargement…" }: { label?: string }) {
  return (
    <div className="row muted" role="status" style={{ padding: "1rem 0" }}>
      <span className="spinner" aria-hidden />
      <span>{label}</span>
    </div>
  );
}

export function ErrorBox({ message, onRetry }: { message: string | null; onRetry?: () => void }) {
  if (!message) return null;
  return (
    <div className="alert" role="alert">
      {message}{" "}
      {onRetry && (
        <button className="btn sm" onClick={onRetry} style={{ marginLeft: 8 }}>
          Réessayer
        </button>
      )}
    </div>
  );
}

export function Notice({ kind = "info", children }: { kind?: "info" | "success" | "error"; children: React.ReactNode }) {
  return (
    <div className={`alert ${kind === "error" ? "" : kind}`} role={kind === "error" ? "alert" : "status"}>
      {children}
    </div>
  );
}

export function Empty({ children, action }: { children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="card flat center muted" style={{ padding: "1.6rem" }}>
      <p>{children}</p>
      {action}
    </div>
  );
}

export function Badge({ kind, children }: { kind?: "ok" | "warn" | "bad"; children: React.ReactNode }) {
  return <span className={`badge ${kind ?? ""}`}>{children}</span>;
}

export function Progress({ value, warn }: { value: number; warn?: boolean }) {
  const v = Math.max(0, Math.min(1, value));
  return (
    <div className={`progress ${warn ? "warn" : ""}`} role="progressbar" aria-valuenow={Math.round(v * 100)} aria-valuemin={0} aria-valuemax={100}>
      <span style={{ width: `${v * 100}%` }} />
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: (id: string) => React.ReactNode }) {
  const id = useId();
  return (
    <label className="field" htmlFor={id}>
      {label}
      {children(id)}
      {hint && <span className="hint">{hint}</span>}
    </label>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: string }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={t.id === value} onClick={() => onChange(t.id)}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function LinkButton({ href, children, kind }: { href: string; children: React.ReactNode; kind?: "primary" | "accent" }) {
  return (
    <Link className={`btn ${kind ?? ""}`} href={href}>
      {children}
    </Link>
  );
}

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (d && !d.open) d.showModal();
  }, []);
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(e) => e.target === ref.current && onClose()}
      style={{ border: "1px solid var(--line)", borderRadius: 16, padding: "1.2rem", width: "min(94vw, 520px)", background: "var(--surface)", color: "var(--text)" }}
    >
      <div className="row between">
        <h2 style={{ margin: 0 }}>{title}</h2>
        <button className="btn ghost sm" onClick={onClose} aria-label="Fermer">
          ✕
        </button>
      </div>
      <div className="mt">{children}</div>
    </dialog>
  );
}
