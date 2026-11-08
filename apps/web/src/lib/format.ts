// L'API stocke des datetimes naïfs en UTC (Côte d'Ivoire = UTC+0, sans heure d'été).
// On les affiche toujours en UTC pour que le rendu ne dépende pas du fuseau du navigateur.
const TZ = "UTC";

function asDate(iso: string): Date {
  if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) return new Date(`${iso}T00:00:00Z`);
  return new Date(/[zZ]|[+-]\d{2}:?\d{2}$/.test(iso) ? iso : `${iso}Z`);
}

export const fmtDate = (iso: string) =>
  asDate(iso).toLocaleDateString("fr-FR", { weekday: "short", day: "numeric", month: "short", timeZone: TZ });

export const fmtDateLong = (iso: string) =>
  asDate(iso).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: TZ });

export const fmtTime = (iso: string) =>
  asDate(iso).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit", timeZone: TZ });

export const fmtDateTime = (iso: string) => `${fmtDate(iso)} à ${fmtTime(iso)}`;

export function daysUntil(iso: string): number {
  const now = new Date();
  const today = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  const d = asDate(iso);
  const target = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate());
  return Math.round((target - today) / 86400000);
}

export function countdown(iso: string): string {
  const n = daysUntil(iso);
  if (n < 0) return `il y a ${-n} j`;
  if (n === 0) return "aujourd'hui";
  if (n === 1) return "demain";
  return `dans ${n} j`;
}

export const pct = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${Math.round(v * 100)} %`);

export const pad = (n: number) => String(n).padStart(2, "0");

/** Date UTC (YYYY-MM-DD) d'aujourd'hui + n jours. */
export function isoDay(offsetDays = 0): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + offsetDays);
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
}

/** Lundi (YYYY-MM-DD) de la semaine contenant `day`, décalé de `weeks` semaines. */
export function mondayOf(day: string, weeks = 0): string {
  const d = new Date(`${day}T00:00:00Z`);
  const wd = (d.getUTCDay() + 6) % 7;
  d.setUTCDate(d.getUTCDate() - wd + weeks * 7);
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
}

export function addDays(day: string, n: number): string {
  const d = new Date(`${day}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
}

export const WEEKDAYS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"];

export const ROLE_LABEL: Record<string, string> = {
  student: "Élève",
  parent: "Parent",
  teacher: "Enseignant",
  school_admin: "Administrateur d'établissement",
  admin: "Super administrateur",
};
