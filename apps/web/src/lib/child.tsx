"use client";
import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { useAuth } from "./auth";
import { safeStorage } from "./hooks";

interface Child {
  id: number;
  name: string;
  level: string | null;
}
interface ChildState {
  children: Child[];
  childId: number | null;
  setChildId: (id: number) => void;
  loading: boolean;
  /** Pour un parent : l'enfant sélectionné. Pour un élève : undefined (l'API utilise le compte connecté). */
  studentId: number | undefined;
}

const ChildContext = createContext<ChildState>({ children: [], childId: null, setChildId: () => {}, loading: false, studentId: undefined });

export function ChildProvider({ children: kids }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const [list, setList] = useState<Child[]>([]);
  const [childId, setId] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (user?.role !== "parent") {
      setList([]);
      setId(null);
      return;
    }
    setLoading(true);
    api<{ status: string; student_id: number; name: string; level: string | null }[]>("/links")
      .then((rows) => {
        const accepted = rows.filter((r) => r.status === "accepted").map((r) => ({ id: r.student_id, name: r.name, level: r.level }));
        setList(accepted);
        const saved = Number(safeStorage("edu_ci_child"));
        setId(accepted.find((c) => c.id === saved)?.id ?? accepted[0]?.id ?? null);
      })
      .catch(() => setList([]))
      .finally(() => setLoading(false));
  }, [user?.id, user?.role]);

  const value = useMemo<ChildState>(
    () => ({
      children: list,
      childId,
      loading,
      setChildId: (id) => {
        setId(id);
        safeStorage("edu_ci_child", String(id));
      },
      studentId: user?.role === "parent" ? (childId ?? undefined) : undefined,
    }),
    [list, childId, loading, user?.role],
  );
  return <ChildContext.Provider value={value}>{kids}</ChildContext.Provider>;
}

export const useChild = () => useContext(ChildContext);
