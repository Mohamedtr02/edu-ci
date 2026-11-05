"use client";
import Link from "next/link";
import { useState } from "react";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, Notice, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction, useApi } from "@/lib/hooks";
import type { Level, SchoolClass } from "@/lib/types";

export default function ClassesPage() {
  const { user } = useAuth();
  const { data, error, loading, reload } = useApi<SchoolClass[]>("/classes");
  const isStaff = user?.role === "teacher" || user?.role === "school_admin" || user?.role === "admin";
  const trash = useApi<any[]>(isStaff ? "/classes/trash" : null);
  const mySchools = useApi<any[]>(user?.role === "teacher" ? "/schools/mine" : null);
  const activeSchools = (mySchools.data ?? []).filter((s) => s.status === "active" && s.my_status === "active");
  const meta = useApi<{ levels: (Level & { series: string[] })[] }>("/meta");
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [level, setLevel] = useState("3e");
  const [serie, setSerie] = useState("");
  const levelSeries = meta.data?.levels.find((l) => l.code === level)?.series ?? [];
  const [code, setCode] = useState("");
  const [joined, setJoined] = useState<string | null>(null);
  const { run, busy, error: actErr } = useAction();
  if (!user) return null;
  const teacher = user.role === "teacher";
  const head = user.role === "school_admin";
  const join = (path: string) =>
    run(async () => {
      const c = await api<SchoolClass>(path, { body: { code } });
      setJoined(c.name);
      setCode("");
      await reload();
    });

  return (
    <>
      <PageHead
        title={teacher ? "Mes classes" : head ? "Classes de l'établissement" : "Ma classe"}
        subtitle={teacher ? "Un enseignant par matière : chaque collègue rejoint la classe pour sa discipline avec le code enseignant." : undefined}
        actions={teacher && <button className="btn primary" onClick={() => setCreating(true)}>+ Nouvelle classe</button>}
      />
      <ErrorBox message={error ?? actErr} onRetry={reload} />
      {joined && <Notice kind="success">Tu as rejoint {joined}.{teacher ? "" : " Les devoirs de la classe apparaissent dans « Devoirs »."}</Notice>}
      {(user.role === "student" || teacher) && (
        <form className="card row" style={{ margin: "1rem 0" }} onSubmit={(e) => { e.preventDefault(); join(teacher ? "/classes/join-as-teacher" : "/classes/join"); }}>
          <Field label={teacher ? "Rejoindre la classe d'un collègue (code enseignant)" : "Code de classe donné par ton enseignant"}>
            {(id) => <input id={id} value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} maxLength={12} placeholder="ABC123" style={{ maxWidth: 200 }} />}
          </Field>
          <button className="btn primary" disabled={busy || code.length < 4} style={{ alignSelf: "flex-end" }}>Rejoindre</button>
        </form>
      )}
      {loading && !data ? <Loading /> : data && data.length === 0 ? <Empty>{teacher ? "Crée une classe ou rejoins celle d'un collègue." : head ? "Aucune classe : crée-les depuis « Mon établissement »." : "Tu n'as pas encore rejoint de classe."}</Empty> : (
        <div className="grid cols-2">
          {data?.map((c) => (
            <article className="card stack tight" key={c.id}>
              <div className="row between">
                <h2 style={{ margin: 0 }}>{teacher || head || user.role === "admin" ? <Link href={`/classes/${c.id}`} style={{ color: "inherit" }}>{c.name}</Link> : c.name}</h2>
                {c.is_owner && <Badge kind="ok">Professeur principal</Badge>}
              </div>
              <p className="muted small">
                {c.level_label} · {c.member_count} élève(s)
                {c.school && <> · {c.school.name} {c.school.status === "pending" && <Badge kind="warn">rattachement en attente</Badge>}</>}
              </p>
              <ul className="list small" aria-label="Enseignants">
                {c.teachers.map((t) => (
                  <li key={t.teacher_id} className="row between">
                    <span><strong>{t.subject_name}</strong></span>
                    <span className="muted">{t.full_name}{t.teacher_id === user.id && " (toi)"}</span>
                  </li>
                ))}
              </ul>
              {c.join_code && <p className="small">Code élèves : <code style={{ fontSize: "1.1rem", fontWeight: 800 }}>{c.join_code}</code></p>}
              {c.teacher_code && <p className="small">Code enseignants : <code style={{ fontSize: "1.1rem", fontWeight: 800 }}>{c.teacher_code}</code></p>}
              <div className="row" style={{ flexWrap: "wrap" }}>
                {c.is_owner && !c.school && activeSchools.length > 0 && (
                  <select
                    aria-label={`Rattacher ${c.name} à un établissement`}
                    value=""
                    disabled={busy}
                    style={{ width: "auto" }}
                    onChange={(e) => run(async () => { await api(`/classes/${c.id}/school`, { body: { school_id: Number(e.target.value) } }); await reload(); })}
                  >
                    <option value="" disabled>Rattacher à un établissement…</option>
                    {activeSchools.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                  </select>
                )}
                {c.can_manage && (
                  <button
                    className="btn sm danger"
                    disabled={busy}
                    onClick={() => window.confirm(`Mettre « ${c.name} » à la corbeille ? La classe disparaît pour tous ses élèves et enseignants. Elle reste restaurable 30 jours.`) && run(async () => { await api(`/classes/${c.id}`, { method: "DELETE" }); await reload(); await trash.reload(); })}
                  >
                    Supprimer
                  </button>
                )}
              </div>
            </article>
          ))}
        </div>
      )}
      {trash.data && trash.data.length > 0 && (
        <section className="card mt">
          <h2>Corbeille</h2>
          <p className="muted small">Classes supprimées, restaurables avec leurs élèves et leurs devoirs jusqu&apos;à la date indiquée, puis effacées.</p>
          <ul className="list">
            {trash.data.map((t) => (
              <li key={t.id} className="row between">
                <span><strong>{t.name}</strong> <span className="muted small">· {t.level_label} · {t.member_count} élève(s) · effacée le {new Date(t.purge_at).toLocaleDateString("fr-FR")}</span></span>
                <button className="btn sm" disabled={busy} onClick={() => run(async () => { await api(`/classes/${t.id}/restore`, { method: "POST" }); await reload(); await trash.reload(); })}>Restaurer</button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {creating && (
        <Modal title="Nouvelle classe" onClose={() => setCreating(false)}>
          <form className="stack" onSubmit={(e) => { e.preventDefault(); run(async () => { await api("/classes", { body: { name, level, serie: levelSeries.length ? serie : null } }); setCreating(false); setName(""); await reload(); }); }}>
            <Field label="Nom">{(id) => <input id={id} required minLength={2} value={name} onChange={(e) => setName(e.target.value)} placeholder="3ème A" />}</Field>
            <Field label="Niveau">{(id) => <select id={id} value={level} onChange={(e) => { setLevel(e.target.value); setSerie(""); }}>{meta.data?.levels.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}</select>}</Field>
            {levelSeries.length > 0 && <Field label="Série">{(id) => <select id={id} required value={serie} onChange={(e) => setSerie(e.target.value)}><option value="">Choisir…</option>{levelSeries.map((s) => <option key={s}>{s}</option>)}</select>}</Field>}
            <p className="small muted">Tu deviens professeur principal de la classe pour ta matière. Donne le code enseignant à tes collègues des autres matières.</p>
            <button className="btn primary" disabled={busy}>Créer</button>
          </form>
        </Modal>
      )}
    </>
  );
}
