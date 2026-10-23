"use client";
import Link from "next/link";
import { useState } from "react";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, Notice, PageHead, Tabs } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useChild } from "@/lib/child";
import { addDays, fmtDate, fmtTime, isoDay, mondayOf, WEEKDAYS } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { Session, Subject } from "@/lib/types";

type Conflict = { type: string; label: string; start: string; end: string };
type Tab = "week" | "constraints" | "auto";

export default function PlanningPage() {
  const { user } = useAuth();
  const { studentId, childId, loading: kidsLoading } = useChild();
  const [tab, setTab] = useState<Tab>("week");
  if (!user) return null;
  if (user.role === "parent" && kidsLoading) return <Loading />;
  if (user.role === "parent" && !childId) return <Empty action={<Link className="btn primary" href="/family">Ajouter un enfant</Link>}>Associe d&apos;abord un enfant pour gérer son planning.</Empty>;
  if (user.role !== "student" && user.role !== "parent") return <Empty>Le planning est réservé aux élèves et aux parents.</Empty>;
  const parent = user.role === "parent";

  return (
    <>
      <PageHead title={parent ? "Planning de mon enfant" : "Mon planning"} subtitle={parent ? "Impose des créneaux, fixe des objectifs, reste attentif aux conflits." : "Organise tes révisions, manuellement ou automatiquement."} />
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[{ id: "week", label: "Semaine" }, { id: "constraints", label: "Disponibilités & objectif" }, { id: "auto", label: "Planning automatique" }]} />
      {tab === "week" && <Week studentId={studentId} parent={parent} />}
      {tab === "constraints" && <Constraints studentId={studentId} />}
      {tab === "auto" && <Auto studentId={studentId} />}
    </>
  );
}

function Week({ studentId, parent }: { studentId?: number; parent: boolean }) {
  const [monday, setMonday] = useState(mondayOf(isoDay()));
  const { data, error, loading, reload } = useApi<Session[]>("/planning/sessions", {
    student_id: studentId,
    start: `${monday}T00:00:00`,
    end: `${addDays(monday, 6)}T23:59:59`,
  });
  const [editing, setEditing] = useState<Session | "new" | null>(null);
  const days = Array.from({ length: 7 }, (_, i) => addDays(monday, i));
  const today = isoDay();

  return (
    <div className="stack">
      <div className="row between">
        <div className="row">
          <button className="btn sm" onClick={() => setMonday(addDays(monday, -7))} aria-label="Semaine précédente">←</button>
          <strong>Semaine du {fmtDate(monday)}</strong>
          <button className="btn sm" onClick={() => setMonday(addDays(monday, 7))} aria-label="Semaine suivante">→</button>
          <button className="btn sm ghost" onClick={() => setMonday(mondayOf(isoDay()))}>Aujourd&apos;hui</button>
        </div>
        <button className="btn primary" onClick={() => setEditing("new")}>+ Ajouter une séance</button>
      </div>
      <ErrorBox message={error} onRetry={reload} />
      {loading && !data ? <Loading /> : (
        <div className="week">
          {days.map((d) => {
            const list = (data ?? []).filter((s) => s.start_at.slice(0, 10) === d);
            return (
              <div key={d} className={`day ${d === today ? "today" : ""}`}>
                <h4>{fmtDate(d)}</h4>
                {list.length === 0 && <span className="small muted">—</span>}
                {list.map((s) => (
                  <button key={s.id} className={`slot ${s.status === "done" ? "done" : ""} ${s.mandatory ? "mand" : ""} ${s.late ? "late" : ""}`} onClick={() => setEditing(s)}>
                    <strong>{fmtTime(s.start_at)}–{fmtTime(s.end_at)}</strong>
                    <br />{s.title}{s.mandatory && " 🔒"}
                  </button>
                ))}
              </div>
            );
          })}
        </div>
      )}
      <p className="small muted">🔒 créneau obligatoire (imposé par un parent ou préparation obligatoire) · contour rouge : séance en retard</p>
      {editing && (
        <SessionModal
          session={editing === "new" ? null : editing}
          studentId={studentId}
          parent={parent}
          defaultDay={days.includes(today) ? today : monday}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); reload(); }}
        />
      )}
    </div>
  );
}

function SessionModal({ session, studentId, parent, defaultDay, onClose, onSaved }: { session: Session | null; studentId?: number; parent: boolean; defaultDay: string; onClose: () => void; onSaved: () => void }) {
  const subjects = useApi<Subject[]>("/subjects");
  const [title, setTitle] = useState(session?.title ?? "");
  const [day, setDay] = useState(session?.start_at.slice(0, 10) ?? defaultDay);
  const [start, setStart] = useState(session?.start_at.slice(11, 16) ?? "17:00");
  const [end, setEnd] = useState(session?.end_at.slice(11, 16) ?? "17:45");
  const [subjectId, setSubjectId] = useState("");
  const [mandatory, setMandatory] = useState(false);
  const [conflicts, setConflicts] = useState<Conflict[]>([]);
  const { run, busy, error, setError } = useAction();
  const lockedForStudent = !!session && session.mandatory && session.source === "parent" && !parent;

  async function save(force: boolean) {
    setConflicts([]);
    await run(async () => {
      try {
        const times = { start_at: `${day}T${start}:00`, end_at: `${day}T${end}:00` };
        if (session) await api(`/planning/sessions/${session.id}`, { method: "PATCH", body: { title, ...times, force } });
        else await api("/planning/sessions", { body: { student_id: studentId, title, subject_id: subjectId ? Number(subjectId) : null, ...times, mandatory, force } });
        onSaved();
      } catch (e) {
        if (e instanceof ApiError && e.status === 409) {
          setConflicts(e.data?.conflicts ?? []);
          setError(e.message);
          return;
        }
        throw e;
      }
    });
  }

  async function act(fn: () => Promise<unknown>) {
    await run(async () => { await fn(); onSaved(); });
  }

  return (
    <Modal title={session ? "Séance" : "Nouvelle séance"} onClose={onClose}>
      <div className="stack">
        {lockedForStudent && <Notice>Ce créneau est imposé par ton parent. Tu peux le marquer comme fait ou lui demander de le modifier.</Notice>}
        {session?.note && <p className="small muted">{session.note}</p>}
        <ErrorBox message={error} />
        {conflicts.length > 0 && (
          <div className="alert info">
            <strong>Conflits :</strong>
            <ul>{conflicts.map((c, i) => <li key={i}>{c.label} ({fmtTime(c.start)}–{fmtTime(c.end)})</li>)}</ul>
            <button className="btn sm" onClick={() => save(true)} disabled={busy}>Enregistrer quand même</button>
          </div>
        )}
        <Field label="Intitulé">{(id) => <input id={id} value={title} disabled={lockedForStudent} onChange={(e) => setTitle(e.target.value)} placeholder="Réviser Thalès" />}</Field>
        <div className="form-grid">
          <Field label="Jour">{(id) => <input id={id} type="date" value={day} disabled={lockedForStudent} onChange={(e) => setDay(e.target.value)} />}</Field>
          <Field label="Début">{(id) => <input id={id} type="time" value={start} disabled={lockedForStudent} onChange={(e) => setStart(e.target.value)} />}</Field>
          <Field label="Fin">{(id) => <input id={id} type="time" value={end} disabled={lockedForStudent} onChange={(e) => setEnd(e.target.value)} />}</Field>
        </div>
        {!session && (
          <Field label="Matière (facultatif)">
            {(id) => (
              <select id={id} value={subjectId} onChange={(e) => setSubjectId(e.target.value)}>
                <option value="">—</option>
                {subjects.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            )}
          </Field>
        )}
        {!session && parent && (
          <label className="checkbox"><input type="checkbox" checked={mandatory} onChange={(e) => setMandatory(e.target.checked)} /> Créneau imposé (l&apos;élève ne peut pas le déplacer)</label>
        )}
        <div className="row">
          {!lockedForStudent && <button className="btn primary" disabled={busy || title.trim().length < 2} onClick={() => save(false)}>Enregistrer</button>}
          {session && session.status === "planned" && !parent && <button className="btn" disabled={busy} onClick={() => act(() => api(`/planning/sessions/${session.id}`, { method: "PATCH", body: { status: "done" } }))}>Marquer comme fait</button>}
          {session && session.status === "done" && !parent && <button className="btn" disabled={busy} onClick={() => act(() => api(`/planning/sessions/${session.id}`, { method: "PATCH", body: { status: "planned" } }))}>Remettre à faire</button>}
          {lockedForStudent && session && <button className="btn" disabled={busy} onClick={() => act(() => api(`/planning/sessions/${session.id}/request-change`, { method: "POST" }))}>Demander un changement</button>}
          {session && !lockedForStudent && <button className="btn danger" disabled={busy} onClick={() => act(() => api(`/planning/sessions/${session.id}`, { method: "DELETE" }))}>Supprimer</button>}
        </div>
      </div>
    </Modal>
  );
}

const KIND_LABEL: Record<string, string> = { available: "Disponible pour réviser", school: "Cours", activity: "Activité", rest: "Repos" };

function Constraints({ studentId }: { studentId?: number }) {
  const list = useApi<any[]>("/planning/constraints", { student_id: studentId });
  const goal = useApi<{ sessions_per_week: number | null; set_by_parent: boolean }>("/planning/goal", { student_id: studentId });
  const [form, setForm] = useState({ weekday: "0", start_time: "17:00", end_time: "19:00", kind: "available", label: "" });
  const [goalValue, setGoalValue] = useState("");
  const { run, busy, error } = useAction();
  const g = goal.data?.sessions_per_week;

  return (
    <div className="grid cols-2">
      <section className="card stack">
        <h2>Plages hebdomadaires</h2>
        <p className="muted small">Renseigne tes cours et activités (plages occupées) et les moments où tu peux réviser. Le planning automatique n&apos;utilise que les plages « disponible ».</p>
        <ErrorBox message={error ?? list.error} />
        {list.loading ? <Loading /> : (
          <ul className="list">
            {(list.data ?? []).map((c) => (
              <li key={c.id} className="row between">
                <span><strong>{WEEKDAYS[c.weekday]}</strong> {c.start_time}–{c.end_time} <Badge kind={c.kind === "available" ? "ok" : undefined}>{KIND_LABEL[c.kind]}</Badge> {c.label}</span>
                <button className="btn sm danger" disabled={busy} onClick={() => run(async () => { await api(`/planning/constraints/${c.id}`, { method: "DELETE" }); await list.reload(); })} aria-label="Supprimer">✕</button>
              </li>
            ))}
            {list.data?.length === 0 && <li className="muted">Aucune plage pour l&apos;instant.</li>}
          </ul>
        )}
        <form className="stack" onSubmit={(e) => { e.preventDefault(); run(async () => { await api("/planning/constraints", { body: { student_id: studentId, ...form, weekday: Number(form.weekday) } }); await list.reload(); }); }}>
          <div className="form-grid">
            <Field label="Jour">{(id) => <select id={id} value={form.weekday} onChange={(e) => setForm({ ...form, weekday: e.target.value })}>{WEEKDAYS.map((d, i) => <option key={i} value={i}>{d}</option>)}</select>}</Field>
            <Field label="Type">{(id) => <select id={id} value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>{Object.entries(KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}</Field>
            <Field label="De">{(id) => <input id={id} type="time" value={form.start_time} onChange={(e) => setForm({ ...form, start_time: e.target.value })} />}</Field>
            <Field label="À">{(id) => <input id={id} type="time" value={form.end_time} onChange={(e) => setForm({ ...form, end_time: e.target.value })} />}</Field>
          </div>
          <Field label="Libellé (facultatif)">{(id) => <input id={id} value={form.label} maxLength={80} onChange={(e) => setForm({ ...form, label: e.target.value })} />}</Field>
          <button className="btn primary" disabled={busy}>Ajouter la plage</button>
        </form>
      </section>

      <section className="card stack" style={{ alignSelf: "start" }}>
        <h2>Objectif hebdomadaire</h2>
        {g ? <p><span className="stat">{g}</span> séances par semaine {goal.data?.set_by_parent && <Badge kind="warn">Fixé par un parent</Badge>}</p> : <p className="muted">Aucun objectif défini.</p>}
        <form className="row" onSubmit={(e) => { e.preventDefault(); run(async () => { await api("/planning/goal", { method: "PUT", body: { student_id: studentId, sessions_per_week: Number(goalValue) } }); setGoalValue(""); await goal.reload(); }); }}>
          <input aria-label="Séances par semaine" type="number" min={1} max={21} required value={goalValue} onChange={(e) => setGoalValue(e.target.value)} placeholder="Séances / semaine" style={{ width: 170 }} />
          <button className="btn primary" disabled={busy}>Définir</button>
        </form>
      </section>
    </div>
  );
}

function Auto({ studentId }: { studentId?: number }) {
  const [opts, setOpts] = useState({ horizon_days: "7", session_minutes: "45" });
  const [plan, setPlan] = useState<{ sessions: any[]; unplaced: any[] } | null>(null);
  const [saved, setSaved] = useState<number | null>(null);
  const { run, busy, error } = useAction();
  const body = (dry: boolean) => ({ student_id: studentId, horizon_days: Number(opts.horizon_days), session_minutes: Number(opts.session_minutes), dry_run: dry });

  return (
    <div className="stack">
      <section className="card stack">
        <h2>Générer un planning</h2>
        <p className="muted small">Le moteur place d&apos;abord les étapes de préparation des devoirs, puis les révisions des matières les plus fragiles, dans les plages disponibles, en évitant tout conflit. Tu vérifies avant d&apos;enregistrer.</p>
        <div className="form-grid">
          <Field label="Horizon (jours)">{(id) => <input id={id} type="number" min={1} max={28} value={opts.horizon_days} onChange={(e) => setOpts({ ...opts, horizon_days: e.target.value })} />}</Field>
          <Field label="Durée d'une séance (min)">{(id) => <input id={id} type="number" min={15} max={120} step={5} value={opts.session_minutes} onChange={(e) => setOpts({ ...opts, session_minutes: e.target.value })} />}</Field>
        </div>
        <ErrorBox message={error} />
        <div><button className="btn primary" disabled={busy} onClick={() => { setSaved(null); run(async () => setPlan(await api("/planning/auto", { body: body(true) }))); }}>Proposer un planning</button></div>
      </section>

      {saved !== null && <Notice kind="success">{saved} séance(s) ajoutée(s) à ton planning.</Notice>}
      {plan && (
        <section className="card stack">
          <h2>Proposition</h2>
          {plan.sessions.length === 0 ? <p className="muted">Aucune séance à proposer sur cette période.</p> : (
            <ul className="list">
              {plan.sessions.map((s, i) => (
                <li key={i}>
                  <div className="row between"><strong>{s.title}</strong><span className="small">{fmtDate(s.start_at)} · {fmtTime(s.start_at)}–{fmtTime(s.end_at)}</span></div>
                  <div className="small muted">{s.reason}</div>
                </li>
              ))}
            </ul>
          )}
          {plan.unplaced.length > 0 && (
            <div className="alert info">
              <strong>Non placé :</strong>
              <ul>{plan.unplaced.map((u, i) => <li key={i}>{u.title} — {u.reason}</li>)}</ul>
              Ajoute des plages disponibles ou allonge l&apos;horizon.
            </div>
          )}
          {plan.sessions.length > 0 && (
            <div><button className="btn primary" disabled={busy} onClick={() => run(async () => { const r = await api<{ sessions: any[] }>("/planning/auto", { body: body(false) }); setSaved(r.sessions.length); setPlan(null); })}>Enregistrer ces séances</button></div>
          )}
        </section>
      )}
    </div>
  );
}
