"use client";
import { useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ErrorBox, Field, Notice } from "./ui";

const TOPICS = [
  ["compte", "Compte et connexion"],
  ["parent", "Lien parent / élève"],
  ["classe", "Classe ou école"],
  ["contenu", "Erreur dans un contenu"],
  ["partenariat", "Partenariat (école, établissement)"],
  ["autre", "Autre"],
] as const;

export default function SupportForm() {
  const { user } = useAuth();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [topic, setTopic] = useState<string>("compte");
  const [message, setMessage] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (user) {
      setName((n) => n || user.full_name);
      setEmail((m) => m || user.email || "");
    }
  }, [user]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setSent((await api<{ detail: string }>("/support", { body: { name, email, topic, message } })).detail);
      setMessage("");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  if (sent) return <Notice kind="success">{sent}</Notice>;
  return (
    <form className="card stack" onSubmit={submit}>
      <h2>Écrire à l&apos;assistance</h2>
      <ErrorBox message={error} />
      <Field label="Ton nom">{(id) => <input id={id} required minLength={2} maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
      <Field label="Adresse e-mail pour la réponse">{(id) => <input id={id} type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
      <Field label="Sujet">
        {(id) => (
          <select id={id} value={topic} onChange={(e) => setTopic(e.target.value)}>
            {TOPICS.map(([v, l]) => (
              <option key={v} value={v}>{l}</option>
            ))}
          </select>
        )}
      </Field>
      <Field label="Message" hint="Ne donne jamais ton mot de passe : l'assistance ne te le demandera pas.">
        {(id) => <textarea id={id} required minLength={10} maxLength={5000} rows={6} value={message} onChange={(e) => setMessage(e.target.value)} />}
      </Field>
      <div><button className="btn primary" disabled={busy}>{busy ? "Envoi…" : "Envoyer"}</button></div>
    </form>
  );
}
