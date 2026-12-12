import { useEffect, useState } from "react";
import { Settings as Gear } from "lucide-react";
import logo from "../../assets/logo.jpg";
import { NetworkBadge } from "./components/NetworkBadge";
import { SettingsDrawer } from "./components/SettingsDrawer";
import { CutDialog } from "./components/trim/CutDialog";
import { CLIP_EXTENSION, CutterContext, type CutSource } from "./state/cutter";
import { isActive, type Quality } from "./domain/types";
import { DownloadsPage } from "./pages/DownloadsPage";
import { ExtensionsPage } from "./pages/ExtensionsPage";
import { useAction, useLive, useServices } from "./state/context";
import { usePhoneSync } from "./state/usePhoneSync";
import { useQueueLinks } from "./state/useQueueLinks";

type Route = "downloads" | "extensions";
const routeFromHash = (): Route => (location.hash === "#extensions" ? "extensions" : "downloads");

/** Phone-only effects (share sheet, waiting links, saving files) live in their own hook. */
function PhoneSync() { usePhoneSync(); return null; }

export default function App({ pcAddress }: { pcAddress?: string }) {
  const { device, pending } = useServices();
  const { connected, jobs, runs } = useLive();
  const act = useAction();
  const [route, setRoute] = useState<Route>(routeFromHash);
  const [settingsOpen, setSettingsOpen] = useState(() => location.hash === "#pair");
  const [cutting, setCutting] = useState<CutSource | null>(null);
  // The big mascot only shows on the empty home screen; elsewhere it sits in the header.
  const empty = route === "downloads" && !jobs.length && !runs.some((r) => r.ext_id === CLIP_EXTENSION);

  useEffect(() => {
    const on = () => { setRoute(routeFromHash()); if (location.hash === "#pair") setSettingsOpen(true); };
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);

  const busy = jobs.filter(isActive).length;
  useEffect(() => { document.title = busy ? `(${busy}) Downloader` : "Downloader"; }, [busy]);

  const send = useQueueLinks();
  const queue = (urls: string[]) => act(async () => {
    await send(urls.join("\n"), (localStorage.getItem("quality") as Quality) || "best");
    location.hash = "";
  });
  const waiting = pending?.list().length ?? 0;

  return (
    <CutterContext.Provider value={setCutting}>
    <div className="mx-auto min-h-screen max-w-3xl px-4 pb-16 pt-[env(safe-area-inset-top)]">
      {device.kind === "app" && <PhoneSync />}
      <header className="flex items-center gap-2 py-3 sm:gap-3">
        <a href="#" className="flex items-center gap-2 font-display text-xl font-bold">
          {!empty && <img src={logo} alt="" width={64} height={64} className="size-14 sm:size-16" />}
          <span className="max-sm:sr-only">Downloader</span>
        </a>
        <span className="ml-auto"><NetworkBadge /></span>
        <nav aria-label="Main" className="flex gap-1">
          {(["downloads", "extensions"] as Route[]).map((r) => (
            <a key={r} href={r === "downloads" ? "#" : "#extensions"} aria-current={route === r ? "page" : undefined}
              className={`rounded-lg px-2 py-1.5 text-sm font-medium capitalize sm:px-3 ${route === r ? "bg-raise text-ink" : "text-soft hover:text-ink"}`}>
              {r}
            </a>
          ))}
        </nav>
        <button className="icon-btn" aria-label="Settings" onClick={() => setSettingsOpen(true)}><Gear size={18} /></button>
      </header>
      {!connected && (
        <p role="status" className="mb-3 text-sm text-bad">
          {device.kind === "app"
            ? <>The PC is not reachable. Start phone mode on the PC and switch on Tailscale here.{" "}
                {device.vpn && <button className="underline" onClick={() => void device.vpn!.open()}>Open Tailscale</button>}</>
            : "Server not reachable, retrying…"}
        </p>
      )}
      {waiting > 0 && <p role="status" className="mb-3 text-sm text-warn">{waiting} {waiting === 1 ? "link waits" : "links wait"} for the PC.</p>}
      <main>{route === "extensions" ? <ExtensionsPage onQueue={(u) => void queue(u)} /> : <DownloadsPage />}</main>
      {settingsOpen && <SettingsDrawer pcAddress={pcAddress} focus={location.hash === "#pair" ? "pair" : undefined}
        onClose={() => { setSettingsOpen(false); if (location.hash === "#pair") location.hash = ""; }} />}
      {cutting && <CutDialog source={cutting} onClose={() => setCutting(null)} />}
    </div>
    </CutterContext.Provider>
  );
}
