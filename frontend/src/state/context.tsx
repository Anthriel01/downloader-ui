import { createContext, useCallback, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import { toast, Toaster } from "sonner";
import type { Api } from "../ports";
import { LiveStore } from "./LiveStore";

export type Tone = "info" | "good" | "bad";
interface Services { api: Api; store: LiveStore; notify: (text: string, tone?: Tone) => void }

const notify = (text: string, tone: Tone = "info") => {
  if (tone === "good") toast.success(text);
  else if (tone === "bad") toast.error(text);
  else toast(text);
};

const Ctx = createContext<Services | null>(null);

export function AppProvider({ api, children }: { api: Api; children: ReactNode }) {
  const [store] = useState(() => new LiveStore(api));
  useEffect(() => store.start(), [store]);
  return (
    <Ctx.Provider value={{ api, store, notify }}>
      {children}
      <Toaster theme="dark" position="bottom-right" />
    </Ctx.Provider>
  );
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
  return useCallback(async (fn: () => Promise<unknown>) => {
    try { await fn(); } catch (e) { notify(e instanceof Error ? e.message : String(e), "bad"); }
  }, []);
}
