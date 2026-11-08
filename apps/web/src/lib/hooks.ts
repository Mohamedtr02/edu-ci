"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, CHANGED_EVENT, errorText } from "./api";

const REFRESH_MS = 60_000;

type Query = Record<string, string | number | boolean | null | undefined>;

/** live : false pour une page qui modifie sans cesse ses propres données (éditeur à sauvegarde automatique). */
export function useApi<T = any>(path: string | null, query?: Query, { live = true }: { live?: boolean } = {}) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(path !== null);
  const seq = useRef(0);
  const key = path === null ? null : path + JSON.stringify(query ?? {});

  const load = useCallback(async (silent = false) => {
    if (path === null) {
      setData(null);
      setLoading(false);
      return;
    }
    const mine = ++seq.current;
    if (!silent) setLoading(true);
    try {
      const res = await api<T>(path, { query });
      if (mine === seq.current) {
        setData(res);
        setError(null);
      }
    } catch (e) {
      // rechargement en arrière-plan : on garde l'affichage plutôt qu'une erreur passagère
      if (mine === seq.current && !silent) setError(errorText(e));
    } finally {
      if (mine === seq.current) setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  useEffect(() => {
    load();
  }, [load]);

  // Données à jour sans actualiser la page : après une modification, au retour sur l'onglet, et toutes les 60 s.
  useEffect(() => {
    if (key === null || !live) return;
    const refresh = () => {
      if (document.visibilityState === "visible") load(true);
    };
    window.addEventListener(CHANGED_EVENT, refresh);
    document.addEventListener("visibilitychange", refresh);
    const t = setInterval(refresh, REFRESH_MS);
    return () => {
      window.removeEventListener(CHANGED_EVENT, refresh);
      document.removeEventListener("visibilitychange", refresh);
      clearInterval(t);
    };
  }, [key, load, live]);

  const reload = useCallback(() => load(), [load]);
  return { data, error, loading, reload, setData };
}

/** Exécute une action asynchrone avec état d'attente et message d'erreur. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(errorText(e));
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, setError, run };
}

export function safeStorage(key: string, value?: string | null): string | null {
  try {
    if (value === undefined) return window.localStorage.getItem(key);
    if (value === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, value);
  } catch {
    /* stockage indisponible : on continue sans */
  }
  return null;
}
