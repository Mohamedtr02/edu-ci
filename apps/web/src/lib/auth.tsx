"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, ApiError, UNAUTHORIZED_EVENT } from "./api";
import { safeStorage } from "./hooks";
import type { User } from "./types";

interface AuthState {
  user: User | null;
  loading: boolean;
  /** Renvoie l'utilisateur, ou le jeton de l'étape du code si la double authentification est active. */
  login: (email: string, password: string) => Promise<User | { mfa_token: string }>;
  loginMfa: (mfaToken: string, code: string) => Promise<User>;
  register: (data: { email: string; password: string; full_name: string; role: string; level?: string; serie?: string; subject_id?: number }) => Promise<User>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      setUser(await api<User>("/auth/me"));
    } catch (e) {
      if (!(e instanceof ApiError) || e.status !== 401) console.warn("Session non vérifiée");
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // Session expirée pendant l'utilisation : on oublie l'utilisateur, AppShell renvoie vers la connexion.
  useEffect(() => {
    const onExpired = () => setUser(null);
    window.addEventListener(UNAUTHORIZED_EVENT, onExpired);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onExpired);
  }, []);

  const value = useMemo<AuthState>(
    () => ({
      user,
      loading,
      refresh,
      async login(email, password) {
        const res = await api<{ user?: User; mfa_required?: boolean; mfa_token?: string }>("/auth/login", { body: { email, password } });
        if (res.mfa_required && res.mfa_token) return { mfa_token: res.mfa_token };
        setUser(res.user!);
        return res.user!;
      },
      async loginMfa(mfaToken, code) {
        const res = await api<{ user: User }>("/auth/login/mfa", { body: { mfa_token: mfaToken, code } });
        setUser(res.user);
        return res.user;
      },
      async register(data) {
        const res = await api<{ user: User }>("/auth/register", { body: data });
        setUser(res.user);
        return res.user;
      },
      async logout() {
        try {
          await api("/auth/logout", { method: "POST" });
        } finally {
          safeStorage("edu_ci_child", null);
          setUser(null);
        }
      },
    }),
    [user, loading, refresh],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth doit être utilisé dans <AuthProvider>");
  return ctx;
}
