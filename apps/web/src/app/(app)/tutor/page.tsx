"use client";
import { useState } from "react";
import TutorChat from "@/components/TutorChat";
import { ErrorBox, Field, Loading, PageHead, Tabs } from "@/components/ui";
import { fmtDateTime } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { Subject } from "@/lib/types";

type Mode = "comprendre" | "reviser" | "exercice" | "correction" | "examen";

const MODES: { id: Mode; label: string; placeholder: string }[] = [
  { id: "comprendre", label: "Comprendre", placeholder: "Explique-moi le théorème de Thalès" },
  { id: "reviser", label: "Réviser", placeholder: "Interroge-moi sur les équations du premier degré" },
  { id: "exercice", label: "Exercice", placeholder: "Je bloque sur cet exercice…" },
  { id: "correction", label: "Correction", placeholder: "Corrige l'exercice 2 du BEPC 2023 de maths" },
  { id: "examen", label: "Préparer un examen", placeholder: "Aide-moi à réviser le BEPC de maths" },
];

export default function TutorPage() {
  const status = useApi<any>("/ai/status");
  const subjects = useApi<Subject[]>("/subjects");
  const convs = useApi<{ id: number; title: string; created_at: string }[]>("/ai/conversations");
  const [active, setActive] = useState<number | null>(null);
  const [mode, setMode] = useState<Mode>("comprendre");
  const [subject, setSubject] = useState("");

  if (status.loading) return <Loading />;
  const current = MODES.find((m) => m.id === mode)!;
  return (
    <>
      <PageHead title="Tuteur IA" subtitle="Explications, entraînement et corrections, à partir des cours, sujets et corrigés de la bibliothèque." />
      <ErrorBox message={status.error} />
      {status.data && !status.data.generative && (
        <div className="alert info" style={{ marginBottom: "1rem" }}>
          Mode local : le tuteur cite les passages des documents et donne des indices, sans IA générative. Un administrateur peut activer un fournisseur d&apos;IA.
        </div>
      )}
      <div className="grid cols-2" style={{ gridTemplateColumns: "minmax(0, 2fr) minmax(0, 1fr)", alignItems: "start" }}>
        <section className="card stack">
          <Tabs<Mode> value={mode} onChange={setMode} tabs={MODES.map((m) => ({ id: m.id, label: m.label }))} />
          <Field label="Matière" hint="Le tuteur cherche d'abord dans les documents de cette matière et de ton niveau.">
            {(id) => (
              <select id={id} value={subject} onChange={(e) => { setSubject(e.target.value); setActive(null); }}>
                <option value="">Toutes les matières</option>
                {subjects.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            )}
          </Field>
          <TutorChat
            conversationId={active}
            subjectId={subject ? Number(subject) : undefined}
            mode={mode}
            placeholder={current.placeholder}
            onConversation={(id) => { setActive(id); convs.reload(); }}
          />
        </section>
        <aside className="card">
          <div className="row between">
            <h2>Conversations</h2>
            <button className="btn sm" onClick={() => setActive(null)}>Nouvelle</button>
          </div>
          {convs.data && convs.data.length === 0 && <p className="muted small">Aucune conversation pour l&apos;instant.</p>}
          <ul className="list">
            {convs.data?.map((c) => (
              <li key={c.id}>
                <button className="btn ghost sm" style={{ textAlign: "left", width: "100%", justifyContent: "flex-start", fontWeight: active === c.id ? 800 : 500 }} onClick={() => setActive(c.id)}>
                  {c.title}
                </button>
                <div className="small muted">{fmtDateTime(c.created_at)}</div>
              </li>
            ))}
          </ul>
        </aside>
      </div>
    </>
  );
}
