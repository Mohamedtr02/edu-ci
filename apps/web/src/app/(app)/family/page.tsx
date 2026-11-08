"use client";
import Link from "next/link";
import { useState } from "react";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, Notice, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction, useApi } from "@/lib/hooks";
import type { Level } from "@/lib/types";

/** Le parent crée le compte de son enfant (sans adresse e-mail) : connexion par identifiant. */
function ChildForm({ onDone }: { onDone: () => void }) {
  const meta = useApi<{ levels: (Level & { series: string[] })[] }>("/meta");
  const [form, setForm] = useState({ full_name: "", level: "", serie: "", password: "" });
  const [created, setCreated] = useState<string | null>(null);
  const { run, busy, error } = useAction();
  const series = meta.data?.levels.find((l) => l.code === form.level)?.series ?? [];
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setForm({ ...form, [k]: e.target.value });
  return (
    <form
      className="card stack"
      onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          const r = await api<{ detail: string }>("/links/children", { body: { ...form, serie: series.length ? form.serie : null } });
          setCreated(r.detail);
          setForm({ full_name: "", level: "", serie: "", password: "" });
          onDone();
        });
      }}
    >
      <h2>Créer le compte de mon enfant</h2>
      <p className="muted small">Pour un enfant qui n&apos;a pas d&apos;adresse e-mail. Il se connectera avec un identifiant et le mot de passe que tu choisis. Plus tard, il pourra ajouter sa propre adresse dans « Mon compte ».</p>
      <ErrorBox message={error} />
      {created && <Notice kind="success">{created}. Note-le : il servira à chaque connexion.</Notice>}
      <Field label="Nom complet de l'enfant">{(id) => <input id={id} required minLength={2} maxLength={120} value={form.full_name} onChange={set("full_name")} />}</Field>
      <Field label="Niveau">
        {(id) => (
          <select id={id} required value={form.level} onChange={set("level")}>
            <option value="" disabled>—</option>
            {meta.data?.levels.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
          </select>
        )}
      </Field>
      {series.length > 0 && (
        <Field label="Série">
          {(id) => (
            <select id={id} required value={form.serie} onChange={set("serie")}>
              <option value="" disabled>—</option>
              {series.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          )}
        </Field>
      )}
      <Field label="Mot de passe de l'enfant" hint="8 caractères au minimum.">
        {(id) => <input id={id} type="password" autoComplete="new-password" minLength={8} required value={form.password} onChange={set("password")} />}
      </Field>
      <div><button className="btn primary" disabled={busy}>{busy ? "Création…" : "Créer le compte"}</button></div>
    </form>
  );
}

function ChildPassword({ child, onClose }: { child: any; onClose: () => void }) {
  const [password, setPassword] = useState("");
  const [ok, setOk] = useState<string | null>(null);
  const { run, busy, error } = useAction();
  return (
    <Modal title={`Mot de passe de ${child.name}`} onClose={onClose}>
      {ok ? <Notice kind="success">{ok}</Notice> : (
        <form className="stack" onSubmit={(e) => { e.preventDefault(); run(async () => setOk((await api<{ detail: string }>(`/links/children/${child.student_id}/password`, { body: { password } })).detail)); }}>
          <ErrorBox message={error} />
          <Field label="Nouveau mot de passe" hint="Ton enfant sera déconnecté de ses autres appareils.">
            {(id) => <input id={id} type="password" autoComplete="new-password" minLength={8} required value={password} onChange={(e) => setPassword(e.target.value)} />}
          </Field>
          <div><button className="btn primary" disabled={busy}>Enregistrer</button></div>
        </form>
      )}
    </Modal>
  );
}

/** L'élève ne retire pas un parent lui-même : il envoie une demande, examinée par l'assistance. */
function RemovalRequest({ link, onClose, onDone }: { link: any; onClose: () => void; onDone: () => void }) {
  const [reason, setReason] = useState("");
  const [confidential, setConfidential] = useState(false);
  const [ok, setOk] = useState<string | null>(null);
  const { run, busy, error } = useAction();
  return (
    <Modal title={`Demander le retrait de ${link.name}`} onClose={onClose}>
      {ok ? <Notice kind="success">{ok}</Notice> : (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              setOk((await api<{ detail: string }>(`/links/${link.id}/removal-request`, { body: { reason, confidential } })).detail);
              onDone();
            });
          }}
        >
          <p className="muted small">L&apos;assistance Edu-CI examine chaque demande. En général, elle contacte le parent avant de décider.</p>
          <ErrorBox message={error} />
          <Field label="Pourquoi ?">{(id) => <textarea id={id} required minLength={10} maxLength={3000} rows={5} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
          <label className="row" style={{ alignItems: "flex-start", gap: "0.5rem" }}>
            <input type="checkbox" checked={confidential} onChange={(e) => setConfidential(e.target.checked)} style={{ width: "auto", marginTop: 4 }} />
            <span><strong>Je suis en danger ou je ne me sens pas en sécurité.</strong> Ma demande est traitée en priorité et en toute confidentialité : ce parent ne sera ni contacté ni prévenu.</span>
          </label>
          <p className="muted small">En cas de danger immédiat, appelle les secours ou parle à un adulte de confiance.</p>
          <div><button className="btn primary" disabled={busy}>{busy ? "Envoi…" : "Envoyer la demande"}</button></div>
        </form>
      )}
    </Modal>
  );
}

/** Autorisations fixées par le parent pour un enfant : plage horaire, durée quotidienne, résultats vus par l'établissement. */
function Controls({ child, onClose }: { child: any; onClose: () => void }) {
  const { data, error, reload } = useApi<any>(`/parental/${child.student_id}`);
  const [form, setForm] = useState<{ start_time: string; end_time: string; daily_minutes: string; share: boolean } | null>(null);
  const [saved, setSaved] = useState(false);
  const a = useAction();
  const f = form ?? (data && { start_time: data.mine.start_time ?? "", end_time: data.mine.end_time ?? "",
                               daily_minutes: data.mine.daily_minutes ? String(data.mine.daily_minutes) : "", share: data.mine.share_results_with_school });
  return (
    <Modal title={`Autorisations — ${child.name}`} onClose={onClose}>
      <ErrorBox message={error ?? a.error} onRetry={reload} />
      {!f ? <Loading /> : (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            a.run(async () => {
              await api(`/parental/${child.student_id}`, { method: "PUT", body: { start_time: f.start_time || null, end_time: f.end_time || null,
                daily_minutes: f.daily_minutes ? Number(f.daily_minutes) : null, share_results_with_school: f.share } });
              setSaved(true);
              await reload();
            });
          }}
        >
          <p className="small muted">Aujourd&apos;hui : {data.minutes_used_today} min d&apos;utilisation active{data.allowed_now ? "" : " · accès en pause en ce moment"}.</p>
          <fieldset className="stack tight">
            <legend><strong>Plage horaire</strong> <span className="muted small">(heure de Côte d&apos;Ivoire, laisser vide = toute la journée)</span></legend>
            <div className="row">
              <Field label="De">{(id) => <input id={id} type="time" value={f.start_time} onChange={(e) => setForm({ ...f, start_time: e.target.value })} />}</Field>
              <Field label="À">{(id) => <input id={id} type="time" value={f.end_time} onChange={(e) => setForm({ ...f, end_time: e.target.value })} />}</Field>
            </div>
            <p className="muted small">Une plage comme 20:00 → 07:00 passe minuit.</p>
          </fieldset>
          <Field label="Durée maximale par jour (minutes)" hint="15 à 720 minutes ; laisser vide = sans limite. Seul le temps actif sur le site compte.">
            {(id) => <input id={id} type="number" min={15} max={720} step={15} value={f.daily_minutes} onChange={(e) => setForm({ ...f, daily_minutes: e.target.value })} style={{ maxWidth: 140 }} />}
          </Field>
          <label className="row small" style={{ gap: "0.5rem" }}>
            <input type="checkbox" checked={f.share} onChange={(e) => setForm({ ...f, share: e.target.checked })} style={{ width: "auto" }} />
            L&apos;établissement peut voir les résultats de mon enfant (ses enseignants les voient toujours).
          </label>
          <p className="muted small">Si plusieurs parents fixent des règles, la plus stricte s&apos;applique. Ton enfant voit ces règles.</p>
          {saved && <Notice kind="success">Autorisations enregistrées.</Notice>}
          <div className="row">
            <button className="btn primary" disabled={a.busy}>Enregistrer</button>
            <button type="button" className="btn" onClick={onClose}>Fermer</button>
          </div>
        </form>
      )}
    </Modal>
  );
}

/** Ce que voit l'élève : les règles en vigueur (transparence). */
function MyRules() {
  const { data } = useApi<any>("/parental/status");
  if (!data || (!data.windows?.length && !data.daily_minutes && data.share_results_with_school !== false)) return null;
  return (
    <section className="card stack tight mt">
      <h2>Autorisations fixées par mes parents</h2>
      {!data.allowed && <Notice kind="info">{data.reason}</Notice>}
      <ul className="small">
        {data.windows?.map(([a, b]: string[]) => <li key={a + b}>Accès de {a} à {b}</li>)}
        {data.daily_minutes && <li>{data.daily_minutes} min par jour au maximum (aujourd&apos;hui : {data.minutes_used} min)</li>}
        {data.share_results_with_school === false && <li>Ton établissement ne voit pas tes résultats (tes enseignants, si).</li>}
      </ul>
    </section>
  );
}

export default function FamilyPage() {
  const { user } = useAuth();
  const { data, error, loading, reload } = useApi<any[]>("/links");
  const [email, setEmail] = useState("");
  const [inviteCode, setInviteCode] = useState("");
  const [inviteOk, setInviteOk] = useState<string | null>(null);
  const [sent, setSent] = useState<string | null>(null);
  const [pwdChild, setPwdChild] = useState<any | null>(null);
  const [removal, setRemoval] = useState<any | null>(null);
  const [controls, setControls] = useState<any | null>(null);
  const { run, busy, error: actErr } = useAction();
  if (!user) return null;
  const parent = user.role === "parent";

  return (
    <>
      <PageHead
        title={parent ? "Mes enfants" : "Mes parents"}
        subtitle={parent ? "L'enfant doit accepter ta demande avant que tu voies ses données." : "Un parent ne voit ta progression qu'après ton accord."}
      />
      <ErrorBox message={error ?? actErr} onRetry={reload} />
      {parent && (
        <form className="card stack" onSubmit={(e) => { e.preventDefault(); run(async () => { const r = await api<{ detail: string }>("/links", { body: { student_email: email } }); setSent(r.detail); setEmail(""); await reload(); }); }}>
          <h2>Mon enfant a déjà un compte</h2>
          <Field label="Adresse e-mail ou identifiant du compte élève">{(id) => <input id={id} type="text" autoCapitalize="none" required value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
          <div><button className="btn primary" disabled={busy}>Envoyer la demande</button></div>
          {sent && <Notice kind="success">{sent}</Notice>}
        </form>
      )}
      {parent && (
        <form className="card stack mt" onSubmit={(e) => { e.preventDefault(); run(async () => { const r = await api<{ detail: string }>("/links/invite-code", { body: { code: inviteCode } }); setInviteOk(r.detail); setInviteCode(""); await reload(); }); }}>
          <h2>J&apos;ai un code de l&apos;établissement</h2>
          <p className="muted small">L&apos;établissement de ton enfant peut te remettre un code parent. Il ne sert qu&apos;une fois et reste valable 30 jours.</p>
          <Field label="Code parent">{(id) => <input id={id} required minLength={10} maxLength={20} autoCapitalize="characters" value={inviteCode} onChange={(e) => setInviteCode(e.target.value.toUpperCase())} placeholder="ABCDE-FGHJK" style={{ maxWidth: 220 }} />}</Field>
          <div><button className="btn primary" disabled={busy}>Associer mon enfant</button></div>
          {inviteOk && <Notice kind="success">{inviteOk}</Notice>}
        </form>
      )}
      <div className="mt">
        {loading && !data ? <Loading /> : data && data.length === 0 ? <Empty>{parent ? "Aucun enfant associé." : "Aucune demande reçue."}</Empty> : (
          <ul className="list card">
            {data?.map((l) => (
              <li key={l.id} className="row between">
                <div>
                  <strong>{l.name}</strong> {l.level && <span className="muted small">· {l.level}</span>}{" "}
                  {l.status === "accepted" ? <Badge kind="ok">Associé</Badge> : <Badge kind="warn">En attente</Badge>}{" "}
                  {l.removal_requested && <Badge kind="warn">Demande de retrait en cours</Badge>}
                  {l.username && <div className="muted small">Identifiant de connexion : <strong>{l.username}</strong></div>}
                </div>
                <div className="row">
                  {!parent && l.status !== "accepted" && (
                    <>
                      <button className="btn sm primary" disabled={busy} onClick={() => run(async () => { await api(`/links/${l.id}/accept`, { method: "POST" }); await reload(); })}>Accepter</button>
                      <button className="btn sm danger" disabled={busy} onClick={() => window.confirm("Refuser cette demande ?") && run(async () => { await api(`/links/${l.id}`, { method: "DELETE" }); await reload(); })}>Refuser</button>
                    </>
                  )}
                  {!parent && l.status === "accepted" && !l.removal_requested && (
                    <button className="btn sm" onClick={() => setRemoval(l)}>Demander le retrait</button>
                  )}
                  {parent && l.status === "accepted" && <button className="btn sm" onClick={() => setControls(l)}>Autorisations</button>}
                  {parent && l.can_reset_password && <button className="btn sm" onClick={() => setPwdChild(l)}>Changer son mot de passe</button>}
                  {parent && (
                    <button className="btn sm danger" disabled={busy} onClick={() => window.confirm("Ne plus suivre cet enfant ? Il faudra une nouvelle demande pour le suivre à nouveau.") && run(async () => { await api(`/links/${l.id}`, { method: "DELETE" }); await reload(); })}>
                      {l.status === "accepted" ? "Ne plus suivre" : "Annuler la demande"}
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
      {parent && <div className="mt"><ChildForm onDone={reload} /></div>}
      {!parent && <MyRules />}
      {!parent && (
        <p className="muted small mt">
          Un problème avec un parent associé ? Utilise « Demander le retrait » ou écris à l&apos;<Link href="/assistance">assistance</Link>.
        </p>
      )}
      {pwdChild && <ChildPassword child={pwdChild} onClose={() => setPwdChild(null)} />}
      {controls && <Controls child={controls} onClose={() => setControls(null)} />}
      {removal && <RemovalRequest link={removal} onClose={() => setRemoval(null)} onDone={reload} />}
    </>
  );
}
