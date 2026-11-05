"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import PublicShell from "@/components/PublicShell";
import { ErrorBox, Field } from "@/components/ui";
import { errorText } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/hooks";
import type { Level, Subject } from "@/lib/types";

export default function RegisterPage() {
  const { register } = useAuth();
  const router = useRouter();
  const meta = useApi<{ levels: (Level & { series: string[] })[]; subjects: Subject[] }>("/meta");
  const [role, setRole] = useState("student");
  const [form, setForm] = useState({ full_name: "", email: "", password: "", level: "", serie: "", subject_id: "" });
  const series = meta.data?.levels.find((l) => l.code === form.level)?.series ?? [];
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setForm({ ...form, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { subject_id, ...rest } = form;
      await register({
        ...rest,
        role,
        level: role === "student" ? form.level : undefined,
        serie: role === "student" && series.length ? form.serie : undefined,
        subject_id: role === "teacher" ? Number(subject_id) : undefined,
      });
      router.replace("/dashboard");
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <PublicShell>
      <form className="card stack auth-box" onSubmit={submit}>
        <h1>Créer un compte</h1>
        <ErrorBox message={error} />
        <Field label="Je suis">
          {(id) => (
            <select id={id} value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="student">Élève</option>
              <option value="parent">Parent</option>
              <option value="teacher">Enseignant</option>
            </select>
          )}
        </Field>
        <Field label="Nom complet">{(id) => <input id={id} required minLength={2} autoComplete="name" value={form.full_name} onChange={set("full_name")} />}</Field>
        {role === "student" && (
          <Field label="Niveau scolaire">
            {(id) => (
              <select id={id} required value={form.level} onChange={(e) => setForm({ ...form, level: e.target.value, serie: "" })}>
                <option value="">Choisir…</option>
                {meta.data?.levels.map((l) => (
                  <option key={l.code} value={l.code}>{l.label}</option>
                ))}
              </select>
            )}
          </Field>
        )}
        {role === "student" && series.length > 0 && (
          <Field label="Série">
            {(id) => (
              <select id={id} required value={form.serie} onChange={set("serie")}>
                <option value="">Choisir…</option>
                {series.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            )}
          </Field>
        )}
        {role === "teacher" && (
          <Field label="Matière enseignée" hint="Un enseignant par matière : tu rejoindras les classes pour cette matière.">
            {(id) => (
              <select id={id} required value={form.subject_id} onChange={set("subject_id")}>
                <option value="">Choisir…</option>
                {meta.data?.subjects.map((s) => (
                  <option key={s.id} value={s.id}>{s.name}</option>
                ))}
              </select>
            )}
          </Field>
        )}
        <Field label="Adresse e-mail">{(id) => <input id={id} type="email" required autoComplete="email" value={form.email} onChange={set("email")} />}</Field>
        <Field label="Mot de passe" hint="8 caractères minimum">
          {(id) => <input id={id} type="password" required minLength={8} autoComplete="new-password" value={form.password} onChange={set("password")} />}
        </Field>
        <button className="btn primary" disabled={busy}>{busy ? "Création…" : "Créer mon compte"}</button>
        <p className="small center"><Link href="/inscrire-etablissement">Vous dirigez un établissement ? Inscription des établissements</Link></p>
        <p className="muted small center">
          En continuant, tu acceptes les <Link href="/conditions">conditions d&apos;utilisation</Link> et la <Link href="/confidentialite">politique de confidentialité</Link>.
        </p>
      </form>
    </PublicShell>
  );
}
