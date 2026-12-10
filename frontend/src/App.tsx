import { useEffect, useState } from "react";
import { ArrowDownToLine, Moon, Settings as Gear, Sun } from "lucide-react";
import type { Quality } from "./domain/types";
import { SettingsDrawer } from "./components/SettingsDrawer";
import { DownloadsPage } from "./pages/DownloadsPage";
import { ExtensionsPage } from "./pages/ExtensionsPage";
import { useAction, useLive, useServices } from "./state/context";

type Route = "downloads" | "extensions";
const routeFromHash = (): Route => (location.hash === "#extensions" ? "extensions" : "downloads");
const initialDark = () =>
  (localStorage.getItem("theme") ?? (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark";

export default function App() {
  const { api, store, notify, toasts } = useServices();
  const { connected, jobs } = useLive();
  const act = useAction();
  const [route, setRoute] = useState<Route>(routeFromHash);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [dark, setDark] = useState(initialDark);

  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    localStorage.setItem("theme", dark ? "dark" : "light");
  }, [dark]);
  useEffect(() => {
    const on = () => setRoute(routeFromHash());
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);

  const busy = jobs.filter((j) => j.status === "downloading" || j.status === "resolving" || j.status === "queued").length;
  useEffect(() => { document.title = busy ? `(${busy}) Downloader` : "Downloader"; }, [busy]);

  const queue = (urls: string[]) => act(async () => {
    const r = await api.createJobs(urls, (localStorage.getItem("quality") as Quality) || "best");
    store.addJobs(r.jobs);
    notify(`${r.jobs.length} links added to the queue`, "good");
    location.hash = "";
  });

  return (
    <div className="mx-auto min-h-screen max-w-5xl px-3 pb-16 sm:px-6">
      <header className="flex flex-wrap items-center gap-3 py-4">
        <a href="#" className="flex items-center gap-2 font-display text-xl font-bold">
          <span className="grid size-9 place-items-center rounded-lg bg-ink text-sheet"><ArrowDownToLine size={19} /></span>
          Downloader
        </a>
        <nav aria-label="Main" className="ml-2 flex gap-1">
          {(["downloads", "extensions"] as Route[]).map((r) => (
            <a key={r} href={r === "downloads" ? "#" : "#extensions"} aria-current={route === r ? "page" : undefined}
              className={`rounded-full px-3.5 py-1.5 text-sm font-semibold capitalize ${route === r ? "bg-sheet" : "text-soft hover:text-ink"}`}>
              {r}
            </a>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-1">
          {!connected && <span role="status" className="mr-2 text-xs font-semibold text-bad">Server not reachable, retrying</span>}
          <button className="icon-btn" aria-label={dark ? "Use light theme" : "Use dark theme"} onClick={() => setDark(!dark)}>
            {dark ? <Sun size={18} /> : <Moon size={18} />}
          </button>
          <button className="icon-btn" aria-label="Settings" onClick={() => setSettingsOpen(true)}><Gear size={18} /></button>
        </div>
      </header>
      <main>{route === "extensions" ? <ExtensionsPage onQueue={(u) => void queue(u)} /> : <DownloadsPage />}</main>
      {settingsOpen && <SettingsDrawer onClose={() => setSettingsOpen(false)} />}
      <div aria-live="polite" className="fixed bottom-4 right-4 z-50 flex max-w-sm flex-col gap-2">
        {toasts.map((t) => (
          <p key={t.id} className={`rounded-lg border-l-4 bg-ink px-4 py-3 text-sm text-sheet shadow-lg ${t.tone === "bad" ? "border-bad" : t.tone === "good" ? "border-good" : "border-blue"}`}>
            {t.text}
          </p>
        ))}
      </div>
    </div>
  );
}
