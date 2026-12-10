import { createContext, useContext, useEffect, useState, useSyncExternalStore, useCallback, type ReactNode } from "react";
import type { Api } from "../ports";
import { LiveStore } from "./LiveStore";

export interface Toast { id: number; tone: "info" | "good" | "bad"; text: string }
interface Services { api: Api; store: LiveStore; notify: (text: string, tone?: Toast["tone"]) => void }

const Ctx = createContext<(Services & { toasts: Toast[] }) | null>(null);

export function AppProvider({ api, children }: { api: Api; children: ReactNode }) {
  const [store] = useState(() => new LiveStore(api));
  const [toasts, setToasts] = useState<Toast[]>([]);
  const notify = useCallback((text: string, tone: Toast["tone"] = "info") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-3), { id, tone, text }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 6000);
  }, []);
  useEffect(() => store.start(), [store]);
  return <Ctx.Provider value={{ api, store, notify, toasts }}>{children}</Ctx.Provider>;
}

export function useServices() {
  const c = useContext(Ctx);
  if (!c) throw new Error("AppProvider is missing");
  return c;
}
export function useLive() {
  const { store } = useServices();
  return useSyncExternalStore(store.subscribe, store.getSnapshot);
}
/** Wrap an action so failures become a readable toast. */
export function useAction() {
  const { notify } = useServices();
  return useCallback(
    async (fn: () => Promise<unknown>) => {
      try { await fn(); } catch (e) { notify(e instanceof Error ? e.message : String(e), "bad"); }
    },
    [notify],
  );
}
