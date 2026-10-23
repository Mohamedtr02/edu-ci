"use client";
import { useState } from "react";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { countdown, fmtDate, fmtDateLong } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { OfficialExam } from "@/lib/types";

export default function OfficialExamsPage() {
  const { user } = useAuth();
  const { data, error, loading, reload } = useApi<OfficialExam[]>("/official-exams");
  const [editing, setEditing] = useState<OfficialExam | "new" | null>(null);
  const { run, busy, error: actErr } = useAction();
  const admin = user?.role === "admin";

  return (
    <>
      <PageHead title="Examens officiels" subtitle="Une date n'est présentée comme officielle que si une source officielle est citée." actions={admin && <button className="btn primary" onClick={() => setEditing("new")}>+ Ajouter</button>} />
      <ErrorBox message={error ?? actErr} onRetry={reload} />
      {loading && !data ? <Loading /> : data && data.length === 0 ? <Empty>Aucune échéance enregistrée.</Empty> : (
        <div className="grid cols-2">
          {data?.map((e) => (
            <article className="card stack tight" key={e.id}>
              <div className="row"><Badge>{e.exam}</Badge><Badge>{e.session_year}</Badge>{e.is_official ? <Badge kind="ok">Officielle</Badge> : <Badge kind="warn">À confirmer</Badge>}</div>
              <h2 style={{ margin: 0 }}>{e.label}</h2>
              {e.date_start ? (
                <p><strong>{fmtDateLong(e.date_start)}</strong>{e.date_end && e.date_end !== e.date_start && <> au {fmtDateLong(e.date_end)}</>} <span className="muted">({countdown(e.date_start)})</span></p>
              ) : <p className="muted">Date non publiée.</p>}
              <p className="small muted">{e.status_label}</p>
              <p className="small muted">
                {e.source_url ? <>Source : <a href={e.source_url} target="_blank" rel="noopener noreferrer">{e.source_name || e.source_url}</a></> : "Aucune source."} · mis à jour le {fmtDate(e.updated_at)}
              </p>
              {admin && (
                <div className="row">
                  <button className="btn sm" onClick={() => setEditing(e)}>Modifier</button>
                  <button className="btn sm danger" disabled={busy} onClick={() => window.confirm("Supprimer cette échéance ?") && run(async () => { await api(`/official-exams/${e.id}`, { method: "DELETE" }); await reload(); })}>Supprimer</button>
                </div>
              )}
            </article>
          ))}
        </div>
      )}
      {editing && <ExamForm exam={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); reload(); }} />}
    </>
  );
}

function ExamForm({ exam, onClose, onSaved }: { exam: OfficialExam | null; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState({
    exam: exam?.exam ?? "BEPC", label: exam?.label ?? "", session_year: String(exam?.session_year ?? new Date().getFullYear() + 1),
    date_start: exam?.date_start ?? "", date_end: exam?.date_end ?? "", status: exam?.status ?? "unconfirmed", source_name: exam?.source_name ?? "", source_url: exam?.source_url ?? "",
  });
  const { run, busy, error } = useAction();
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  return (
    <Modal title={exam ? "Modifier l'échéance" : "Nouvelle échéance"} onClose={onClose}>
      <form className="stack" onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          const body = { ...f, session_year: Number(f.session_year), date_start: f.date_start || null, date_end: f.date_end || null };
          if (exam) await api(`/official-exams/${exam.id}`, { method: "PUT", body });
          else await api("/official-exams", { body });
          onSaved();
        });
      }}>
        <ErrorBox message={error} />
        <div className="form-grid">
          <Field label="Examen">{(id) => <select id={id} value={f.exam} onChange={set("exam")}><option>BEPC</option><option>BAC</option><option>CEPE</option></select>}</Field>
          <Field label="Session (année)">{(id) => <input id={id} type="number" value={f.session_year} onChange={set("session_year")} />}</Field>
        </div>
        <Field label="Libellé">{(id) => <input id={id} required value={f.label} onChange={set("label")} />}</Field>
        <div className="form-grid">
          <Field label="Début">{(id) => <input id={id} type="date" value={f.date_start} onChange={set("date_start")} />}</Field>
          <Field label="Fin">{(id) => <input id={id} type="date" value={f.date_end} onChange={set("date_end")} />}</Field>
        </div>
        <Field label="Statut" hint="« Confirmée » exige une date de début et une URL de source officielle.">{(id) => <select id={id} value={f.status} onChange={set("status")}><option value="unconfirmed">À confirmer</option><option value="confirmed">Confirmée (source officielle)</option></select>}</Field>
        <Field label="Nom de la source">{(id) => <input id={id} value={f.source_name} onChange={set("source_name")} />}</Field>
        <Field label="URL de la source">{(id) => <input id={id} type="url" value={f.source_url} onChange={set("source_url")} placeholder="https://…" />}</Field>
        <button className="btn primary" disabled={busy}>Enregistrer</button>
      </form>
    </Modal>
  );
}
