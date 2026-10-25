"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Empty, ErrorBox, Field, Loading, Notice, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction, useApi } from "@/lib/hooks";

interface Provider {
  id: string;
  label: string;
  embeddings: boolean;
  needs_key: boolean;
  configured: boolean;
  key_hint: string | null;
  key_source: "interface" | ".env" | null;
  default_chat_model: string;
  default_embedding_model: string;
}

interface Overview {
  chat_provider: string;
  chat_model: string;
  embedding_provider: string;
  embedding_model: string;
  daily_limit: number;
  custom_base_url: string;
  active: boolean;
  providers: Provider[];
  index: { documents_ready: number; chunks: number; documents_to_reindex: number };
  reindex_needed?: boolean;
}

export default function AISettingsPage() {
  const { user } = useAuth();
  const { data, error, loading, setData } = useApi<Overview>(user?.role === "admin" ? "/admin/ai" : null);
  if (user && user.role !== "admin") return <Empty>Page réservée aux administrateurs.</Empty>;
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox message={error} />;
  if (!data) return null;
  return (
    <>
      <PageHead title="Intelligence artificielle" subtitle="Change de fournisseur ou de modèle à tout moment : la modification s'applique dès le message suivant des élèves." />
      <ActiveSettings data={data} onSaved={setData} />
      <UsagePanel model={data.chat_model} />
      <section className="card mt stack">
        <h2>Clés API des fournisseurs</h2>
        <p className="small muted">
          Les clés sont chiffrées en base et ne sont jamais renvoyées au navigateur (seuls les 4 derniers caractères sont affichés).
          Tu peux enregistrer plusieurs fournisseurs et basculer de l&apos;un à l&apos;autre.
        </p>
        <div className="grid cols-2">
          {data.providers.filter((p) => p.id !== "local").map((p) => <ProviderCard key={p.id} p={p} onSaved={setData} />)}
        </div>
      </section>
    </>
  );
}

function ActiveSettings({ data, onSaved }: { data: Overview; onSaved: (o: Overview) => void }) {
  const [f, setF] = useState({
    chat_provider: data.chat_provider, chat_model: data.chat_model, embedding_provider: data.embedding_provider,
    embedding_model: data.embedding_model, daily_limit: String(data.daily_limit), custom_base_url: data.custom_base_url,
  });
  const [models, setModels] = useState<Record<string, string[]>>({});
  const [test, setTest] = useState<{ ok: boolean; sample?: string; error?: string; seconds?: number } | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const { run, busy, error } = useAction();
  const byId = Object.fromEntries(data.providers.map((p) => [p.id, p]));
  const chat = byId[f.chat_provider];
  const emb = byId[f.embedding_provider];

  // Changer de fournisseur propose son modèle par défaut.
  const pickChat = (id: string) => setF({ ...f, chat_provider: id, chat_model: id === data.chat_provider ? data.chat_model : byId[id]?.default_chat_model ?? "" });
  const pickEmb = (id: string) => setF({ ...f, embedding_provider: id, embedding_model: id === data.embedding_provider ? data.embedding_model : byId[id]?.default_embedding_model ?? "" });

  const loadModels = (id: string) =>
    run(async () => {
      const r = await api<{ models: string[] }>(`/admin/ai/models/${id}`);
      setModels((m) => ({ ...m, [id]: r.models }));
    });

  useEffect(() => setTest(null), [f.chat_provider, f.chat_model]);

  return (
    <section className="card stack">
      <div className="row between">
        <h2 style={{ margin: 0 }}>Réglages actifs</h2>
        {data.active ? <Badge kind="ok">Actif : {byId[data.chat_provider]?.label}{data.chat_model && ` · ${data.chat_model}`}</Badge> : <Badge kind="bad">Fournisseur non configuré</Badge>}
      </div>
      <ErrorBox message={error} />
      {saved && <Notice kind="success">{saved}</Notice>}
      <form className="stack" onSubmit={(e) => {
        e.preventDefault();
        setSaved(null);
        run(async () => {
          const r = await api<Overview>("/admin/ai", { method: "PUT", body: { ...f, daily_limit: Number(f.daily_limit) } });
          onSaved(r);
          setSaved(r.reindex_needed ? "Enregistré. Le modèle d'embeddings a changé : lance la réindexation des documents ci-dessous." : "Enregistré : les élèves utilisent maintenant ces réglages.");
        });
      }}>
        <h3>Tuteur (génération des réponses)</h3>
        <div className="form-grid">
          <Field label="Fournisseur">
            {(id) => (
              <select id={id} value={f.chat_provider} onChange={(e) => pickChat(e.target.value)}>
                {data.providers.map((p) => <option key={p.id} value={p.id} disabled={!p.configured}>{p.label}{!p.configured ? " — clé manquante" : ""}</option>)}
              </select>
            )}
          </Field>
          {f.chat_provider !== "local" && (
            <Field label="Modèle" hint={models[f.chat_provider] ? `${models[f.chat_provider].length} modèle(s) disponibles` : "Saisis l'identifiant ou charge la liste."}>
              {(id) => (
                <div className="row" style={{ flexWrap: "nowrap" }}>
                  <input id={id} list={`models-${f.chat_provider}`} required value={f.chat_model} onChange={(e) => setF({ ...f, chat_model: e.target.value })} placeholder={chat?.default_chat_model || "identifiant du modèle"} />
                  <datalist id={`models-${f.chat_provider}`}>{models[f.chat_provider]?.map((m) => <option key={m} value={m} />)}</datalist>
                  <button type="button" className="btn sm" disabled={busy} onClick={() => loadModels(f.chat_provider)}>Charger</button>
                </div>
              )}
            </Field>
          )}
        </div>
        {f.chat_provider !== "local" && (
          <div className="row">
            <button type="button" className="btn sm" disabled={busy || !f.chat_model} onClick={() => run(async () => setTest(await api("/admin/ai/test", { body: { provider: f.chat_provider, model: f.chat_model } })))}>
              Tester ce modèle
            </button>
            {test && (test.ok ? <span className="small">✅ {test.seconds} s — « {test.sample} »</span> : <span className="small" style={{ color: "var(--danger)" }}>❌ {test.error}</span>)}
          </div>
        )}

        <h3>Recherche dans les documents</h3>
        <p className="small muted">
          Sans modèle d&apos;embeddings, le tuteur trouve les passages par mots-clés (gratuit, sans clé). Un modèle d&apos;embeddings
          ajoute une recherche par le sens (« sémantique »), utile quand l&apos;élève n&apos;emploie pas les mêmes mots que le document.
        </p>
        <div className="form-grid">
          <Field label="Embeddings">
            {(id) => (
              <select id={id} value={f.embedding_provider} onChange={(e) => pickEmb(e.target.value)}>
                <option value="none">Aucun (mots-clés seulement)</option>
                {data.providers.filter((p) => p.embeddings).map((p) => <option key={p.id} value={p.id} disabled={!p.configured}>{p.label}{!p.configured ? " — clé manquante" : ""}</option>)}
              </select>
            )}
          </Field>
          {f.embedding_provider !== "none" && (
            <Field label="Modèle d'embeddings">{(id) => <input id={id} required value={f.embedding_model} onChange={(e) => setF({ ...f, embedding_model: e.target.value })} placeholder={emb?.default_embedding_model} />}</Field>
          )}
        </div>

        <h3>Autres réglages</h3>
        <div className="form-grid">
          <Field label="Messages par élève et par jour">{(id) => <input id={id} type="number" min={1} max={1000} required value={f.daily_limit} onChange={(e) => setF({ ...f, daily_limit: e.target.value })} />}</Field>
          <Field label="URL de l'API compatible OpenAI" hint="Pour « Autre » : OpenRouter, Ollama (http://localhost:11434/v1)…">
            {(id) => <input id={id} type="url" value={f.custom_base_url} onChange={(e) => setF({ ...f, custom_base_url: e.target.value })} placeholder="https://…/v1" />}
          </Field>
        </div>
        <div><button className="btn primary" disabled={busy}>Enregistrer les réglages</button></div>
      </form>

      <div className="card flat stack tight">
        <strong>Index des documents</strong>
        <span className="small">{data.index.documents_ready} document(s) prêt(s), {data.index.chunks} passage(s). <Link href="/admin/documents">Gérer les documents</Link></span>
        {data.index.documents_to_reindex > 0 && (
          <div className="row">
            <span className="small">{data.index.documents_to_reindex} document(s) indexé(s) avec un autre modèle d&apos;embeddings.</span>
            <button className="btn sm" disabled={busy} onClick={() => run(async () => { await api("/documents/reindex", { method: "POST" }); setSaved("Réindexation lancée en arrière-plan."); })}>Réindexer</button>
          </div>
        )}
      </div>
    </section>
  );
}

function ProviderCard({ p, onSaved }: { p: Provider; onSaved: (o: Overview) => void }) {
  const [key, setKey] = useState("");
  const { run, busy, error } = useAction();
  return (
    <article className="card flat stack tight">
      <div className="row between">
        <strong>{p.label}</strong>
        {p.configured ? <Badge kind="ok">Configuré</Badge> : <Badge>Non configuré</Badge>}
      </div>
      <span className="small muted">
        {p.key_hint ? `Clé ${p.key_hint} (${p.key_source === ".env" ? "fichier .env" : "saisie ici"})` : p.needs_key ? "Aucune clé" : "Clé facultative"}
        {p.embeddings && " · propose des embeddings"}
      </span>
      <ErrorBox message={error} />
      <form className="row" style={{ flexWrap: "nowrap" }} onSubmit={(e) => { e.preventDefault(); run(async () => { onSaved(await api(`/admin/ai/keys/${p.id}`, { method: "PUT", body: { api_key: key } })); setKey(""); }); }}>
        <input type="password" autoComplete="off" aria-label={`Clé API ${p.label}`} placeholder={p.key_hint ? "Nouvelle clé" : "Coller la clé API"} value={key} onChange={(e) => setKey(e.target.value)} minLength={8} required />
        <button className="btn sm primary" disabled={busy || key.length < 8}>Enregistrer</button>
        {p.key_source === "interface" && (
          <button type="button" className="btn sm danger" disabled={busy} onClick={() => window.confirm(`Supprimer la clé ${p.label} ?`) && run(async () => onSaved(await api(`/admin/ai/keys/${p.id}`, { method: "DELETE" })))}>✕</button>
        )}
      </form>
    </article>
  );
}

interface Usage {
  by_model: { purpose: string; provider: string; model: string; calls: number; input_tokens: number; output_tokens: number; cost_usd: number | null; cached: number }[];
  today_calls: number;
  month_cost_usd: number;
  monthly_budget_usd: number;
  budget_exceeded: boolean;
  global_daily_limit: number;
  unknown_prices: string[];
}
const PURPOSE: Record<string, string> = { tuteur: "Tuteur", indices: "Indices", test: "Tests" };

function UsagePanel({ model }: { model: string }) {
  const usage = useApi<Usage>("/admin/ai/usage", { days: 30 });
  const settings = useApi<{ global_daily_limit: number; monthly_budget_usd: number; prices: Record<string, number[]> }>("/admin/ai");
  const [f, setF] = useState<{ global: string; budget: string; prices: string } | null>(null);
  const { run, busy, error } = useAction();
  const [saved, setSaved] = useState<string | null>(null);
  const s = settings.data;
  const form = f ?? (s ? {
    global: String(s.global_daily_limit || ""),
    budget: String(s.monthly_budget_usd || ""),
    prices: Object.entries(s.prices).map(([m, p]) => `${m} = ${p[0]} / ${p[1]}`).join("\n"),
  } : null);
  const u = usage.data;
  const total = u?.by_model.reduce((acc, r) => ({ calls: acc.calls + r.calls, tokens: acc.tokens + r.input_tokens + r.output_tokens }), { calls: 0, tokens: 0 });

  return (
    <section className="card mt stack">
      <h2 style={{ margin: 0 }}>Consommation et budget (30 derniers jours)</h2>
      <ErrorBox message={usage.error ?? error} />
      {saved && <Notice kind="success">{saved}</Notice>}
      {u && (
        <>
          <div className="grid cols-3">
            <div className="card flat"><div className="muted small">Coût du mois</div><div className="stat">{u.month_cost_usd.toFixed(2)} $</div>{u.monthly_budget_usd > 0 && <span className="small muted">sur {u.monthly_budget_usd.toFixed(2)} $ de budget</span>}</div>
            <div className="card flat"><div className="muted small">Appels aujourd&apos;hui</div><div className="stat">{u.today_calls}</div>{u.global_daily_limit > 0 && <span className="small muted">limite : {u.global_daily_limit} messages / jour</span>}</div>
            <div className="card flat"><div className="muted small">Sur 30 jours</div><div className="stat">{total?.calls ?? 0}</div><span className="small muted">appels · {(total?.tokens ?? 0).toLocaleString("fr-FR")} jetons</span></div>
          </div>
          {u.budget_exceeded && <div className="alert">Budget du mois dépassé : le tuteur fonctionne en mode local (gratuit) jusqu&apos;au mois prochain ou jusqu&apos;à une hausse du budget.</div>}
          {u.unknown_prices.length > 0 && <Notice>Prix inconnu pour : {u.unknown_prices.join(", ")}. Renseigne-le ci-dessous pour suivre le coût.</Notice>}
          {u.by_model.length > 0 && (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Usage</th><th>Modèle</th><th>Appels</th><th>Dont cache</th><th>Jetons (entrée / sortie)</th><th>Coût</th></tr></thead>
                <tbody>
                  {u.by_model.map((r, i) => (
                    <tr key={i}>
                      <td>{PURPOSE[r.purpose] ?? r.purpose}</td><td>{r.provider} · {r.model}</td><td>{r.calls}</td><td>{r.cached}</td>
                      <td>{r.input_tokens.toLocaleString("fr-FR")} / {r.output_tokens.toLocaleString("fr-FR")}</td>
                      <td>{r.cost_usd === null ? "prix inconnu" : `${r.cost_usd.toFixed(4)} $`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      {form && (
        <form className="stack" onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            const prices: Record<string, number[]> = {};
            for (const line of form.prices.split("\n").map((l) => l.trim()).filter(Boolean)) {
              const m = line.match(/^(.+?)\s*=\s*([\d.,]+)\s*\/\s*([\d.,]+)$/);
              if (!m) throw new Error(`Ligne de prix invalide : « ${line} » (format : modèle = entrée / sortie)`);
              prices[m[1]] = [Number(m[2].replace(",", ".")), Number(m[3].replace(",", "."))];
            }
            await api("/admin/ai/limits", { method: "PUT", body: { global_daily_limit: Number(form.global || 0), monthly_budget_usd: Number((form.budget || "0").replace(",", ".")), prices } });
            setSaved("Limites enregistrées.");
            await usage.reload();
          });
        }}>
          <div className="form-grid">
            <Field label="Messages du tuteur par jour, tous élèves (vide = illimité)">{(id) => <input id={id} type="number" min={0} value={form.global} onChange={(e) => setF({ ...form, global: e.target.value })} />}</Field>
            <Field label="Budget mensuel en dollars (vide = aucun)" hint="Alerte à 80 %, passage automatique en mode local à 100 %.">{(id) => <input id={id} inputMode="decimal" value={form.budget} onChange={(e) => setF({ ...form, budget: e.target.value })} />}</Field>
          </div>
          <Field label="Prix des modèles (dollars par million de jetons)" hint={`Une ligne par modèle : « ${model || "nom-du-modele"} = entrée / sortie ». Les prix des modèles Claude sont déjà connus.`}>
            {(id) => <textarea id={id} value={form.prices} onChange={(e) => setF({ ...form, prices: e.target.value })} placeholder={`${model || "gemini-3-flash-preview"} = 0.5 / 3`} style={{ minHeight: 70 }} />}
          </Field>
          <div className="row">
            <button className="btn primary" disabled={busy}>Enregistrer les limites</button>
            <button type="button" className="btn ghost" disabled={busy} onClick={() => run(async () => { const r = await api<{ deleted: number }>("/admin/ai/cache/clear", { method: "POST" }); setSaved(`${r.deleted} réponse(s) retirée(s) du cache.`); })}>Vider le cache des réponses</button>
          </div>
        </form>
      )}
    </section>
  );
}
