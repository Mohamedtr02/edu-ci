"use client";
import { useState } from "react";
import TutorChat from "@/components/TutorChat";
import { ErrorBox, Loading, PageHead, Tabs } from "@/components/ui";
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

type Conversation = { id: number; title: string; created_at: string };

function Conversations({ items, active, onPick, onNew }: { items: Conversation[] | null; active: number | null; onPick: (id: number) => void; onNew?: () => void }) {
  return (
    <>
      {onNew && (
        <div className="row between">
          <h2>Conversations</h2>
          <button className="btn sm" onClick={onNew}>Nouvelle</button>
        </div>
      )}
      {items && items.length === 0 && <p className="muted small">Aucune conversation pour l&apos;instant.</p>}
      <ul className="list">
        {items?.map((c) => (
          <li key={c.id}>
            <button className="btn ghost sm tutor-conv" style={{ fontWeight: active === c.id ? 800 : 500 }} onClick={() => onPick(c.id)}>
              {c.title}
            </button>
            <div className="small muted">{fmtDateTime(c.created_at)}</div>
          </li>
        ))}
      </ul>
    </>
  );
}

export default function TutorPage() {
  const status = useApi<any>("/ai/status");
  const subjects = useApi<Subject[]>("/subjects");
  const convs = useApi<Conversation[]>("/ai/conversations");
  const [active, setActive] = useState<number | null>(null);
  const [mode, setMode] = useState<Mode>("comprendre");
  const [subject, setSubject] = useState("");
  const [showConvs, setShowConvs] = useState(false); // téléphone : liste repliée par défaut

  if (status.loading) return <Loading />;
  const current = MODES.find((m) => m.id === mode)!;
  const pick = (id: number | null) => { setActive(id); setShowConvs(false); };
  return (
    <>
      <PageHead title="Tuteur IA" subtitle="Explications, entraînement et corrections, à partir des cours, sujets et corrigés de la bibliothèque." />
      <ErrorBox message={status.error} />
      {status.data && !status.data.generative && (
        <div className="alert info" style={{ marginBottom: "1rem" }}>
          Mode local : le tuteur cite les passages des documents et donne des indices, sans IA générative. Un administrateur peut activer un fournisseur d&apos;IA.
        </div>
      )}
      <div className="tutor-layout">
        <section className="card stack tutor-main">
          <div className="tutor-mobile-bar">
            <button className="btn sm" onClick={() => setShowConvs((v) => !v)} aria-expanded={showConvs}>
              {showConvs ? "Fermer" : `Conversations${convs.data?.length ? ` (${convs.data.length})` : ""}`}
            </button>
            <button className="btn sm" onClick={() => pick(null)}>Nouvelle</button>
          </div>
          {showConvs && (
            <div className="tutor-mobile-convs">
              <Conversations items={convs.data} active={active} onPick={pick} />
            </div>
          )}
          <div className="tutor-modes-tabs">
            <Tabs<Mode> value={mode} onChange={setMode} tabs={MODES.map((m) => ({ id: m.id, label: m.label }))} />
          </div>
          <div className="tutor-filters">
            <label className="field tutor-mode-select">
              Mode
              <select value={mode} onChange={(e) => setMode(e.target.value as Mode)}>
                {MODES.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
              </select>
            </label>
            <label className="field">
              Matière
              <select value={subject} onChange={(e) => { setSubject(e.target.value); setActive(null); }}>
                <option value="">Toutes les matières</option>
                {subjects.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
              <span className="hint tutor-hint">Le tuteur cherche d&apos;abord dans les cours de cette matière et de ton niveau.</span>
            </label>
          </div>
          <TutorChat
            conversationId={active}
            subjectId={subject ? Number(subject) : undefined}
            mode={mode}
            placeholder={current.placeholder}
            onConversation={(id) => { setActive(id); convs.reload(); }}
          />
        </section>
        <aside className="card tutor-side">
          <Conversations items={convs.data} active={active} onPick={pick} onNew={() => pick(null)} />
        </aside>
      </div>
    </>
  );
}
