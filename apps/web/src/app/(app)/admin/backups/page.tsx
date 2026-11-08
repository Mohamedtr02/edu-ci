"use client";
import { Badge, Empty, ErrorBox, Loading, PageHead } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/hooks";

const date = (s: string) => new Date(s).toLocaleString("fr-FR", { dateStyle: "medium", timeStyle: "short" });

function RunBadge({ run }: { run: any }) {
  if (run.status !== "completed") return <Badge kind="warn">En cours</Badge>;
  if (run.conclusion === "success") return <Badge kind="ok">Réussie</Badge>;
  return <Badge kind="bad">Échec ({run.conclusion})</Badge>;
}

export default function BackupsPage() {
  const { user } = useAuth();
  const { data, error, loading, reload } = useApi<any>(user?.role === "admin" ? "/admin/backups" : null);
  if (user && user.role !== "admin") return <Empty>Page réservée aux super administrateurs.</Empty>;
  const last = data?.runs?.find((r: any) => r.status === "completed");
  return (
    <>
      <PageHead title="Sauvegardes" subtitle="Export chiffré quotidien de la base (02h30), testé par une restauration, conservé 30 jours." />
      <ErrorBox message={error ?? data?.error} onRetry={reload} />
      {loading && !data ? <Loading /> : data && (
        <div className="stack">
          {!data.configured ? (
            <section className="card stack tight">
              <h2>État non relié</h2>
              <p className="small">
                Pour afficher ici l&apos;état des sauvegardes, ajoute dans Render les variables <code>BACKUP_REPO</code> (propriétaire/nom du dépôt)
                et <code>BACKUP_STATUS_TOKEN</code> : un jeton GitHub « fine-grained » limité à ce dépôt, avec la seule permission
                <em> Actions : lecture</em>. Il ne permet ni de lire le code ni de lancer ou télécharger une sauvegarde.
              </p>
            </section>
          ) : (
            <section className="card stack">
              <div className="row between">
                <h2 style={{ margin: 0 }}>Dernière sauvegarde</h2>
                {last ? <RunBadge run={last} /> : <Badge kind="warn">Aucune</Badge>}
              </div>
              {last && <p className="small">{date(last.created_at)}{last.conclusion === "success" ? " — base exportée, restauration vérifiée, fichier chiffré." : " — à examiner dans GitHub."}</p>}
              {data.runs.length > 0 && (
                <ul className="list small">
                  {data.runs.map((r: any) => (
                    <li key={r.id} className="row between">
                      <span>{date(r.created_at)} <span className="muted">· {r.event === "schedule" ? "automatique" : "manuelle"}</span></span>
                      <span className="row"><RunBadge run={r} /><a href={r.url} target="_blank" rel="noreferrer">Détails</a></span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}
          <section className="card stack tight">
            <h2>Lancer ou restaurer</h2>
            <ul className="small">
              <li>Lancer une sauvegarde : GitHub → Actions → « Sauvegarde » → <em>Run workflow</em>{data.actions_url && <> (<a href={data.actions_url} target="_blank" rel="noreferrer">ouvrir</a>)</>}.</li>
              <li>Restaurer : toujours à la main, en suivant <code>docs/SAUVEGARDES.md</code> (restauration complète ou d&apos;une seule table, ou historique de Neon).</li>
              <li>La restauration n&apos;est volontairement pas possible depuis le site : une session volée ou un clic de trop ne peut pas écraser la base.</li>
            </ul>
          </section>
        </div>
      )}
    </>
  );
}
