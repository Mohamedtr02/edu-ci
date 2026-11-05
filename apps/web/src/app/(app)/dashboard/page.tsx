"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge, Empty, ErrorBox, Loading, PageHead, Progress } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useChild } from "@/lib/child";
import { countdown, fmtDate, fmtDateLong, fmtDateTime, fmtTime, pct, ROLE_LABEL } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { Subject } from "@/lib/types";

export default function DashboardPage() {
  const { user } = useAuth();
  const router = useRouter();
  useEffect(() => { if (user?.role === "school_admin") router.replace("/school"); }, [user, router]);
  if (!user || user.role === "school_admin") return null;
  return (
    <>
      <PageHead title={`Bonjour ${user.full_name.split(" ")[0]} 👋`} subtitle={ROLE_LABEL[user.role]} />
      {user.role === "student" && <StudentDashboard />}
      {user.role === "parent" && <ParentDashboard />}
      {user.role === "teacher" && <TeacherDashboard />}
      {user.role === "admin" && <AdminDashboard />}
    </>
  );
}

const ACTION_LABELS: Record<string, string> = { refaire: "Refaire les exercices", relire: "Relire la leçon", preparer: "Préparer" };

/** Leçons à revoir en priorité, avec la raison (calculé à partir des résultats, sans IA). */
function RevisionCard({ items }: { items: any[] }) {
  return (
    <section className="card">
      <h2>Révisions conseillées</h2>
      <ul className="list">
        {items.map((r) => (
          <li key={r.lesson_id} className="row between">
            <div>
              <strong>{r.lesson_title}</strong> <span className="small muted">· {r.subject_name} · {r.course_title}</span>
              <div className="small muted">{r.reasons.join(" · ")}</div>
            </div>
            <Link className="btn sm" href={`/lessons/${r.lesson_id}`}>{ACTION_LABELS[r.action] ?? "Ouvrir"}</Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

function StudentDashboard() {
  const { data, error, loading, reload } = useApi<any>("/dashboard/student");
  const { run, busy } = useAction();
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return null;
  const p = data.progress;
  const weekRatio = p.sessions.week_planned ? p.sessions.week_done / p.sessions.week_planned : 0;

  return (
    <div className="stack">
      {p.preparations.overdue > 0 && (
        <div className="alert info">
          Tu as {p.preparations.overdue} étape(s) de préparation en retard. <Link href="/assignments">Les rattraper</Link>
        </div>
      )}
      <div className="grid cols-3">
        <div className="card">
          <div className="muted small">Séances cette semaine</div>
          <div className="stat">{p.sessions.week_done}/{p.sessions.week_planned}</div>
          <Progress value={weekRatio} />
          {p.sessions.late > 0 && <p className="small" style={{ color: "var(--danger)", marginTop: 8 }}>{p.sessions.late} séance(s) en retard</p>}
        </div>
        <div className="card">
          <div className="muted small">Préparations terminées</div>
          <div className="stat">{p.preparations.done}</div>
          <p className="small muted" style={{ margin: "6px 0 0" }}>{p.preparations.pending} à faire</p>
        </div>
        <div className="card">
          <div className="muted small">Notifications</div>
          <div className="stat">{data.unread_notifications}</div>
          <Link href="/notifications" className="small">Voir</Link>
        </div>
      </div>

      {data.revision?.length > 0 && <RevisionCard items={data.revision} />}

      <div className="grid cols-2">
        <section className="card">
          <div className="row between"><h2>Aujourd&apos;hui</h2><Link href="/planning" className="small">Planning</Link></div>
          {data.today_sessions.length === 0 ? (
            <p className="muted">Aucune séance prévue. <Link href="/planning">Planifier mes révisions</Link></p>
          ) : (
            <ul className="list">
              {data.today_sessions.map((s: any) => (
                <li key={s.id} className="row between">
                  <div>
                    <strong>{s.title}</strong>
                    <div className="small muted">{fmtTime(s.start_at)} – {fmtTime(s.end_at)}</div>
                  </div>
                  <div className="row">
                    {s.mandatory && <Badge kind="warn">Imposé</Badge>}
                    {s.status === "done" ? <Badge kind="ok">Fait</Badge> : (
                      <button
                        className="btn sm"
                        disabled={busy}
                        onClick={() => run(async () => { await api(`/planning/sessions/${s.id}`, { method: "PATCH", body: { status: "done" } }); await reload(); })}
                      >
                        Terminé
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="card">
          <div className="row between"><h2>À préparer</h2><Link href="/assignments" className="small">Tous les devoirs</Link></div>
          {data.preparations.length === 0 ? (
            <p className="muted">Rien d&apos;urgent dans les 3 prochains jours.</p>
          ) : (
            <ul className="list">
              {data.preparations.map((x: any) => (
                <li key={x.id} className="row between">
                  <div>
                    <strong>{x.title}</strong>
                    <div className="small muted">{fmtDate(x.scheduled_date)} · {x.minutes} min</div>
                  </div>
                  <div className="row">
                    {x.overdue && <Badge kind="bad">En retard</Badge>}
                    {x.mandatory && <Badge kind="warn">Obligatoire</Badge>}
                    <button
                      className="btn sm"
                      disabled={busy}
                      onClick={() => run(async () => { await api(`/preparations/${x.id}/complete`, { method: "POST" }); await reload(); })}
                    >
                      Fait
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <div className="grid cols-2">
        <section className="card">
          <h2>Devoirs à venir</h2>
          {data.assignments.length === 0 ? <p className="muted">Aucun devoir dans les 3 prochaines semaines.</p> : (
            <ul className="list">
              {data.assignments.map((a: any) => (
                <li key={a.id}>
                  <Link href={`/assignments/${a.id}`}><strong>{a.title}</strong></Link>
                  <div className="small muted">{a.subject_name} · {fmtDateTime(a.due_at)} ({countdown(a.due_at)})</div>
                  {a.prep_total > 0 && <Progress value={a.prep_done / a.prep_total} />}
                </li>
              ))}
            </ul>
          )}
        </section>
        <section className="card">
          <h2>Matières</h2>
          {p.subjects.length === 0 ? <p className="muted">Aucun cours disponible pour ton niveau pour le moment.</p> : (
            <ul className="list">
              {p.subjects.map((s: any) => (
                <li key={s.subject_id}>
                  <div className="row between"><strong>{s.name}</strong><span className="small muted">{s.attempted}/{s.total_exercises} exercices · {pct(s.success_rate)}</span></div>
                  <Progress value={s.total_exercises ? s.attempted / s.total_exercises : 0} />
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {data.official_exams.length > 0 && (
        <section className="card">
          <h2>Examen officiel</h2>
          <ul className="list">
            {data.official_exams.map((e: any, i: number) => (
              <li key={i} className="row between">
                <span>{e.label} {e.session_year}</span>
                {e.date_start ? <span>{fmtDateLong(e.date_start)} ({countdown(e.date_start)}) {!e.is_official && <Badge kind="warn">À confirmer</Badge>}</span> : <Badge kind="warn">Date à confirmer</Badge>}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function ParentDashboard() {
  const { loading: lc, children } = useChild();
  const { data, error, loading, reload } = useApi<any>("/dashboard/parent");
  if (loading || lc) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data || data.children.length === 0 || children.length === 0)
    return <Empty action={<Link className="btn primary" href="/family">Ajouter un enfant</Link>}>Aucun enfant associé pour le moment. Envoie une demande à l&apos;adresse e-mail de ton enfant ; il devra l&apos;accepter.</Empty>;
  return (
    <div className="stack">
      {data.children.map((c: any) => (
        <section className="card" key={c.id}>
          <div className="row between">
            <h2>{c.full_name}</h2>
            <Badge>{c.level}</Badge>
          </div>
          <div className="grid cols-3 mt">
            <div><div className="muted small">Réussite moyenne</div><div className="stat">{pct(c.average_success_rate)}</div></div>
            <div><div className="muted small">Séances de la semaine</div><div className="stat">{c.sessions.week_done}/{c.sessions.week_planned}</div>{c.sessions.late > 0 && <span className="small" style={{ color: "var(--danger)" }}>{c.sessions.late} en retard</span>}</div>
            <div><div className="muted small">Préparations</div><div className="stat">{c.preparations.done}</div><span className="small muted">{c.preparations.pending} à faire, {c.preparations.overdue} en retard</span></div>
          </div>
          <div className="grid cols-2 mt">
            <div>
              <h3>Prochains devoirs</h3>
              {c.upcoming_assignments.length === 0 ? <p className="muted small">Aucun devoir proche.</p> : (
                <ul className="list small">
                  {c.upcoming_assignments.map((a: any) => <li key={a.id}><strong>{a.title}</strong><div className="muted">{a.subject_name} · {fmtDateTime(a.due_at)} · préparation {a.prep_done}/{a.prep_total}</div></li>)}
                </ul>
              )}
            </div>
            <div>
              <h3>Notions à renforcer</h3>
              {c.weak_lessons.length === 0 ? <p className="muted small">Aucune difficulté repérée.</p> : (
                <ul className="list small">{c.weak_lessons.map((w: any) => <li key={w.lesson_id}>{w.lesson_title} <span className="muted">· {w.errors} erreur(s)</span></li>)}</ul>
              )}
            </div>
          </div>
        </section>
      ))}
      <div className="row"><Link className="btn" href="/planning">Planning & créneaux imposés</Link><Link className="btn" href="/progress">Résultats détaillés</Link></div>
    </div>
  );
}

function TeacherDashboard() {
  const { data, error, loading, reload } = useApi<any>("/dashboard/teacher");
  if (loading) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return null;
  return (
    <div className="stack">
      {data.subject ? (
        <p className="muted" style={{ margin: 0 }}>Matière enseignée : <strong>{data.subject.name}</strong> — tes devoirs, examens blancs et cours sont dans cette matière.</p>
      ) : (
        <div className="alert info">Ta matière n&apos;est pas renseignée : demande à un administrateur de l&apos;indiquer pour créer des classes et des devoirs.</div>
      )}
    <div className="grid cols-2">
      <section className="card">
        <div className="row between"><h2>Mes classes</h2><Link href="/classes" className="small">Gérer</Link></div>
        {data.classes.length === 0 ? <p className="muted">Crée ta première classe pour inviter tes élèves avec un code.</p> : (
          <ul className="list">
            {data.classes.map((c: any) => (
              <li key={c.id} className="row between">
                <Link href={`/classes/${c.id}`}><strong>{c.name}</strong></Link>
                <span className="small muted">{c.member_count} élève(s){c.is_owner && <> · code <code>{c.join_code}</code></>}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section className="card">
        <div className="row between"><h2>Devoirs à venir</h2><Link href="/assignments" className="small">Tous</Link></div>
        {data.upcoming_assignments.length === 0 ? <p className="muted">Aucun devoir programmé.</p> : (
          <ul className="list">
            {data.upcoming_assignments.map((a: any) => (
              <li key={a.id}>
                <Link href={`/assignments/${a.id}`}><strong>{a.title}</strong></Link>
                <div className="small muted">{a.class_name} · {fmtDateTime(a.due_at)}</div>
                {a.prep_total > 0 && <><div className="small">Préparation : {a.prep_done}/{a.prep_total} étapes</div><Progress value={a.prep_done / a.prep_total} /></>}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
    </div>
  );
}

function AdminDashboard() {
  const { data, error, loading, reload } = useApi<any>("/admin/stats");
  const users = useApi<any[]>("/admin/users");
  const subjects = useApi<Subject[]>("/subjects");
  const [q, setQ] = useState("");
  const { run, busy, error: actErr } = useAction();
  if (loading) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return null;
  const list = (users.data ?? []).filter((u) => !q || (u.email ?? u.username ?? "").includes(q.toLowerCase()) || u.full_name.toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="stack">
      <div className="grid cols-3">
        {Object.entries(data.users_by_role).map(([r, n]) => (
          <div className="card" key={r}><div className="muted small">{ROLE_LABEL[r] ?? r}s</div><div className="stat">{n as number}</div></div>
        ))}
        <div className="card"><div className="muted small">Cours à valider</div><div className="stat">{data.courses_to_validate}</div><Link href="/courses" className="small">Ouvrir le catalogue</Link></div>
        <div className="card"><div className="muted small">Messages IA aujourd&apos;hui</div><div className="stat">{data.ai_messages_today}</div><span className="small muted">Fournisseur : {data.ai_provider}{data.ai_model && ` · ${data.ai_model}`} · limite {data.ai_daily_limit_per_student}/élève</span><br /><Link href="/admin/ai" className="small">Changer de fournisseur</Link></div>
        <div className="card"><div className="muted small">Documents pédagogiques</div><div className="stat">{data.documents}</div><Link href="/admin/documents" className="small">Ajouter cours, sujets et corrigés</Link></div>
      </div>
      <section className="card">
        <div className="row between">
          <h2>Utilisateurs</h2>
          <button className="btn sm" disabled={busy} onClick={() => run(async () => { await api("/admin/reminders", { method: "POST" }); })}>Générer les rappels du jour</button>
        </div>
        <ErrorBox message={actErr} />
        <input aria-label="Rechercher" placeholder="Rechercher un nom ou un e-mail" value={q} onChange={(e) => setQ(e.target.value)} style={{ margin: "0.5rem 0" }} />
        {users.loading ? <Loading /> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>Nom</th><th>E-mail</th><th>Profil</th><th>Matière</th><th>Statut</th><th /></tr></thead>
              <tbody>
                {list.map((u) => (
                  <tr key={u.id}>
                    <td>{u.full_name}</td><td>{u.email ?? u.username}</td><td>{ROLE_LABEL[u.role]}</td>
                    <td>
                      {u.role === "teacher" ? (
                        <select
                          aria-label={`Matière de ${u.full_name}`}
                          value={u.subject_id ?? ""}
                          disabled={busy}
                          onChange={(e) => run(async () => { await api(`/admin/users/${u.id}`, { method: "PATCH", body: { subject_id: Number(e.target.value) } }); await users.reload(); })}
                          style={{ width: "auto" }}
                        >
                          <option value="" disabled>—</option>
                          {subjects.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                        </select>
                      ) : "—"}
                    </td>
                    <td>{u.is_active ? <Badge kind="ok">Actif</Badge> : <Badge kind="bad">Désactivé</Badge>}</td>
                    <td>
                      <Link className="btn sm" href={`/admin/accounts?u=${u.id}`}>Gérer</Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
