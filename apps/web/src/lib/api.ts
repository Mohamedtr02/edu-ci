export class ApiError extends Error {
  status: number;
  data: any;
  constructor(status: number, message: string, data?: any) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

type Query = Record<string, string | number | boolean | null | undefined>;

function detailToText(detail: unknown, status?: number): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d: any) => (typeof d?.msg === "string" ? d.msg.replace(/^Value error, /, "") : ""))
      .filter(Boolean)
      .join(" · ");
  }
  // Réponse sans explication : le plus souvent l'hébergeur (service qui démarre, délai dépassé).
  if (status === 502 || status === 503 || status === 504)
    return `Le serveur ne répond pas pour l'instant (erreur ${status}) : il démarre peut-être (hébergement gratuit) ou la demande a pris trop de temps. Réessaie dans une minute.`;
  if (status) return `Une erreur est survenue (code ${status}).`;
  return "Une erreur est survenue.";
}

/** Émis quand l'API répond 401 (session expirée) : l'application renvoie vers la connexion. */
export const UNAUTHORIZED_EVENT = "edu-ci:unauthorized";
/** Émis après chaque modification réussie : les données affichées se rechargent d'elles-mêmes. */
export const CHANGED_EVENT = "edu-ci:changed";

export async function api<T = any>(
  path: string,
  opts: { method?: string; body?: unknown; form?: FormData; query?: Query } = {},
): Promise<T> {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(opts.query ?? {})) {
    if (v !== undefined && v !== null && v !== "") params.set(k, String(v));
  }
  const qs = params.toString();
  const url = `/api/v1${path}${qs ? `?${qs}` : ""}`;
  let res: Response;
  try {
    res = await fetch(url, {
      method: opts.method ?? (opts.body !== undefined || opts.form ? "POST" : "GET"),
      headers: opts.body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: opts.form ?? (opts.body !== undefined ? JSON.stringify(opts.body) : undefined),
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "Connexion impossible. Vérifie ta connexion Internet et réessaie.");
  }
  if (res.status === 204) {
    if (typeof window !== "undefined") window.dispatchEvent(new Event(CHANGED_EVENT));
    return undefined as T;
  }
  let data: any = null;
  try {
    data = await res.json();
  } catch {
    /* corps vide ou non JSON */
  }
  if (res.status === 401 && !path.startsWith("/auth/") && typeof window !== "undefined") {
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  }
  if (!res.ok) throw new ApiError(res.status, detailToText(data?.detail, res.status), data);
  const method = opts.method ?? (opts.body !== undefined || opts.form ? "POST" : "GET");
  if (method !== "GET" && typeof window !== "undefined") window.dispatchEvent(new Event(CHANGED_EVENT));
  return data as T;
}

export function errorText(e: unknown): string {
  return e instanceof Error ? e.message : "Une erreur est survenue.";
}
