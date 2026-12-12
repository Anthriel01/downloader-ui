import { createContext, useCallback, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import { toast, Toaster } from "sonner";
import type { Api } from "../ports";
import type { Device, PendingQueue, SavedFiles } from "../ports/device";
import { LiveStore } from "./LiveStore";
import type { NetworkStore } from "./NetworkStore";

export type Tone = "info" | "good" | "bad";
interface Services {
  api: Api; store: LiveStore; net: NetworkStore; device: Device; notify: (text: string, tone?: Tone) => void;
  /** Phone app only: links waiting for the PC, files waiting to be reported as delivered. */
  pending?: PendingQueue; saved?: SavedFiles;
  /** Phone app only: forget the PC (pair again). */
  unpair?: () => void;
}

const notify = (text: string, tone: Tone = "info") => {
  if (tone === "good") toast.success(text);
  else if (tone === "bad") toast.error(text);
  else toast(text);
};

const Ctx = createContext<Services | null>(null);

interface ProviderProps {
  api: Api; net: NetworkStore; device: Device; pending?: PendingQueue; saved?: SavedFiles; unpair?: () => void;
  children: ReactNode;
}

export function AppProvider({ api, net, device, pending, saved, unpair, children }: ProviderProps) {
  const [store] = useState(() => new LiveStore(api));
  useEffect(() => store.start(), [store]);
  useEffect(() => net.start(), [net]);
  return (
    <Ctx.Provider value={{ api, store, net, device, notify, pending, saved, unpair }}>
      {children}
      <Toaster theme="dark" position={device.kind === "app" ? "top-center" : "bottom-right"} />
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
export function useNetwork() {
  const { net } = useServices();
  return useSyncExternalStore(net.subscribe, net.getSnapshot);
}
/** Thumbnails and frame strips are skipped while the data saver is on. */
export function usePreviews() {
  return useNetwork().info?.policy.previews ?? true;
}
/** Wrap an action so failures become a readable toast. */
export function useAction() {
  return useCallback(async (fn: () => Promise<unknown>) => {
    try { await fn(); } catch (e) { notify(e instanceof Error ? e.message : String(e), "bad"); }
  }, []);
}
