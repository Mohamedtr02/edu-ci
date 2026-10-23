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
