"use client";
import Link from "next/link";
import { Badge, Empty, ErrorBox, Loading, PageHead } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { useAction, useApi } from "@/lib/hooks";
import type { Notice } from "@/lib/types";

export default function NotificationsPage() {
  const { data, error, loading, reload } = useApi<Notice[]>("/notifications");
  const { run, busy } = useAction();
  return (
    <>
      <PageHead title="Notifications" actions={<button className="btn" disabled={busy || !data?.some((n) => !n.read)} onClick={() => run(async () => { await api("/notifications/read-all", { method: "POST" }); await reload(); })}>Tout marquer comme lu</button>} />
      <ErrorBox message={error} onRetry={reload} />
      {loading && !data ? <Loading /> : data && data.length === 0 ? <Empty>Rien de nouveau.</Empty> : (
        <ul className="list card">
          {data?.map((n) => (
            <li key={n.id}>
              <div className="row between">
                <strong>{n.title} {!n.read && <Badge kind="warn">Nouveau</Badge>}</strong>
                <span className="small muted">{fmtDateTime(n.created_at)}</span>
              </div>
              <p className="small" style={{ margin: "4px 0" }}>{n.body}</p>
              <div className="row">
                {n.link && n.link.startsWith("/") && <Link className="small" href={n.link} onClick={() => !n.read && api(`/notifications/${n.id}/read`, { method: "POST" }).catch(() => {})}>Ouvrir</Link>}
                {!n.read && <button className="btn sm ghost" onClick={() => run(async () => { await api(`/notifications/${n.id}/read`, { method: "POST" }); await reload(); })}>Marquer comme lu</button>}
              </div>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
