import { useEffect, useState } from "react";
import { Settings as Gear } from "lucide-react";
import logo from "../../assets/logo.jpg";
import { SettingsDrawer } from "./components/SettingsDrawer";
import { CutDialog } from "./components/trim/CutDialog";
import { CLIP_EXTENSION, CutterContext, type CutSource } from "./state/cutter";
import { isActive, type Quality } from "./domain/types";
import { DownloadsPage } from "./pages/DownloadsPage";
import { ExtensionsPage } from "./pages/ExtensionsPage";
import { useAction, useLive, useServices } from "./state/context";

type Route = "downloads" | "extensions";
const routeFromHash = (): Route => (location.hash === "#extensions" ? "extensions" : "downloads");

export default function App() {
  const { api, store, notify } = useServices();
  const { connected, jobs, runs } = useLive();
  const act = useAction();
  const [route, setRoute] = useState<Route>(routeFromHash);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [cutting, setCutting] = useState<CutSource | null>(null);
  // The big mascot only shows on the empty home screen; elsewhere it sits in the header.
  const empty = route === "downloads" && !jobs.length && !runs.some((r) => r.ext_id === CLIP_EXTENSION);

  useEffect(() => {
    const on = () => setRoute(routeFromHash());
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);

  const busy = jobs.filter(isActive).length;
  useEffect(() => { document.title = busy ? `(${busy}) Downloader` : "Downloader"; }, [busy]);

  const queue = (urls: string[]) => act(async () => {
    const r = await api.createJobs(urls, (localStorage.getItem("quality") as Quality) || "best");
    store.addJobs(r.jobs);
    notify(`${r.jobs.length} links added to the queue`, "good");
    location.hash = "";
  });

  return (
    <CutterContext.Provider value={setCutting}>
    <div className="mx-auto min-h-screen max-w-3xl px-4 pb-16">
      <header className="flex items-center gap-3 py-3">
        <a href="#" className="flex items-center gap-2 font-display text-xl font-bold">
          {!empty && <img src={logo} alt="" width={64} height={64} className="size-14 sm:size-16" />}
          <span className={empty ? "" : "max-sm:sr-only"}>Downloader</span>
        </a>
        <nav aria-label="Main" className="ml-auto flex gap-1">
          {(["downloads", "extensions"] as Route[]).map((r) => (
            <a key={r} href={r === "downloads" ? "#" : "#extensions"} aria-current={route === r ? "page" : undefined}
              className={`rounded-lg px-3 py-1.5 text-sm font-medium capitalize ${route === r ? "bg-raise text-ink" : "text-soft hover:text-ink"}`}>
              {r}
            </a>
          ))}
        </nav>
        <button className="icon-btn" aria-label="Settings" onClick={() => setSettingsOpen(true)}><Gear size={18} /></button>
      </header>
      {!connected && <p role="status" className="mb-3 text-sm text-bad">Server not reachable, retrying…</p>}
      <main>{route === "extensions" ? <ExtensionsPage onQueue={(u) => void queue(u)} /> : <DownloadsPage />}</main>
      {settingsOpen && <SettingsDrawer onClose={() => setSettingsOpen(false)} />}
      {cutting && <CutDialog source={cutting} onClose={() => setCutting(null)} />}
    </div>
    </CutterContext.Provider>
  );
}
