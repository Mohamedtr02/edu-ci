"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import PublicShell from "@/components/PublicShell";
import { ErrorBox, Field } from "@/components/ui";
import { api, errorText } from "@/lib/api";
import { useAuth } from "@/lib/auth";

/** Inscription d'un établissement par son administrateur (proviseur, directeur, secrétariat) : vérifiée par Edu-CI avant activation. */
export default function RegisterSchoolPage() {
  const { refresh } = useAuth();
  const router = useRouter();
  const [form, setForm] = useState({ full_name: "", function: "", email: "", password: "", name: "", city: "", region: "", contact_phone: "", message: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setForm({ ...form, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/schools/register", { body: form });
      await refresh();
      router.replace("/school");
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <PublicShell>
      <form className="card stack auth-box" onSubmit={submit} style={{ maxWidth: 560 }}>
        <h1>Inscrire mon établissement</h1>
        <p className="muted small">
          Pour les chefs d&apos;établissement, directeurs et secrétariats. L&apos;équipe Edu-CI vérifie chaque demande (un appel au numéro de
          l&apos;établissement est possible) avant de l&apos;activer. Vous pourrez ensuite créer les classes, inviter les enseignants, créer les
          comptes élèves et remettre des codes aux parents.
        </p>
        <ErrorBox message={error} />
        <h2>L&apos;établissement</h2>
        <Field label="Nom de l'établissement">{(id) => <input id={id} required minLength={3} maxLength={160} value={form.name} onChange={set("name")} placeholder="Lycée moderne de …" />}</Field>
        <div className="grid cols-2">
          <Field label="Ville">{(id) => <input id={id} required minLength={2} maxLength={80} value={form.city} onChange={set("city")} />}</Field>
          <Field label="Région (facultatif)">{(id) => <input id={id} maxLength={80} value={form.region} onChange={set("region")} />}</Field>
        </div>
        <Field label="Téléphone de l'établissement" hint="Utilisé pour la vérification.">{(id) => <input id={id} type="tel" required maxLength={40} value={form.contact_phone} onChange={set("contact_phone")} />}</Field>
        <h2>Vous</h2>
        <div className="grid cols-2">
          <Field label="Nom complet">{(id) => <input id={id} required minLength={2} maxLength={120} autoComplete="name" value={form.full_name} onChange={set("full_name")} />}</Field>
          <Field label="Fonction">{(id) => <input id={id} required minLength={2} maxLength={80} value={form.function} onChange={set("function")} placeholder="Proviseur, directrice des études…" />}</Field>
        </div>
        <Field label="Adresse e-mail" hint="Un lien de confirmation vous sera envoyé.">{(id) => <input id={id} type="email" required autoComplete="email" value={form.email} onChange={set("email")} />}</Field>
        <Field label="Mot de passe" hint="8 caractères minimum">
          {(id) => <input id={id} type="password" required minLength={8} autoComplete="new-password" value={form.password} onChange={set("password")} />}
        </Field>
        <Field label="Un mot pour l'équipe (facultatif)">{(id) => <textarea id={id} rows={3} maxLength={2000} value={form.message} onChange={set("message")} />}</Field>
        <button className="btn primary" disabled={busy}>{busy ? "Envoi…" : "Envoyer la demande"}</button>
        <p className="muted small center">
          Vous êtes enseignant ? <Link href="/register">Créez un compte enseignant</Link> puis rejoignez votre établissement avec son code.
          En continuant, vous acceptez les <Link href="/conditions">conditions d&apos;utilisation</Link> et la{" "}
          <Link href="/confidentialite">politique de confidentialité</Link>.
        </p>
      </form>
    </PublicShell>
  );
}
