import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import type { Health, Settings } from "../domain/types";
import { useAction, useServices } from "../state/context";
import { DataSaverFields } from "./settings/DataSaverFields";
import { PairPhone } from "./settings/PairPhone";
import { PhoneConnection } from "./settings/PhoneConnection";

export function SettingsDrawer({ onClose, focus, pcAddress }: { onClose: () => void; focus?: "pair"; pcAddress?: string }) {
  const { api, notify, device } = useServices();
  const act = useAction();
  const [s, setS] = useState<Settings | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal();
    void act(async () => { setS(await api.getSettings()); setHealth(await api.health()); });
  }, [api, act]);
  useEffect(() => { if (s && focus) document.getElementById(focus)?.scrollIntoView({ block: "center" }); }, [s, focus]);

  const close = () => dialog.current?.close(); // closing the dialog returns focus to the gear
  const patch = (p: Partial<Settings>) => setS((v) => (v ? { ...v, ...p } : v));
  const save = () => act(async () => { await api.saveSettings(s!); notify("Settings saved", "good"); close(); });

  return (
    <dialog ref={dialog} onClose={onClose} aria-label="Settings" onClick={(e) => { if (e.target === dialog.current && e.clientX < dialog.current.getBoundingClientRect().left) close(); }}
      className="drawer m-0 ml-auto h-full max-h-full w-full max-w-md overflow-y-auto bg-sheet p-5 pt-[max(1.25rem,env(safe-area-inset-top))] pb-[max(1.25rem,env(safe-area-inset-bottom))] text-ink border-l border-edge backdrop:bg-black/70">
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-2xl font-bold">Settings</h2>
        <button className="icon-btn" aria-label="Close settings" onClick={close}><X size={18} /></button>
      </div>
      {!s ? <p className="text-soft">Loading…</p> : (
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void save(); }}>
          {device.kind === "app" && pcAddress && <PhoneConnection address={pcAddress} />}
          {device.kind === "web" && <PairPhone />}
          <DataSaverFields s={s} patch={patch} />
          <label className="block text-sm font-semibold">Save files {device.kind === "app" ? "on the PC " : ""}to
            <input className="field mt-1 font-mono !text-xs" value={s.download_dir} onChange={(e) => patch({ download_dir: e.target.value })} />
          </label>
          <label className="block text-sm font-semibold">Downloads at the same time: {s.concurrency}
            <input type="range" min={1} max={6} className="mt-1 w-full accent-[var(--accent)]" value={s.concurrency}
              onChange={(e) => patch({ concurrency: Number(e.target.value) })} />
          </label>
          <label className="flex items-center gap-2 text-sm font-semibold">
            <input type="checkbox" className="size-4 accent-[var(--accent)]" checked={s.save_to_subfolders}
              onChange={(e) => patch({ save_to_subfolders: e.target.checked })} />
            One folder per link
          </label>
          <fieldset className="space-y-3 rounded-xl border border-edge p-3">
            <legend className="px-1 text-sm font-semibold">Sign-in cookies</legend>
            <p className="text-xs text-soft">
              Instagram and TikTok often refuse anonymous downloads. Pick the browser where you are signed in, or give an exported cookies.txt. Cookies stay on this computer.
            </p>
            <label className="block text-sm">Browser
              <select className="field mt-1" value={s.cookies_browser}
                onChange={(e) => patch({ cookies_browser: e.target.value as Settings["cookies_browser"] })}>
                <option value="">Don't use browser cookies</option>
                <option value="firefox">Firefox (most reliable on Windows)</option>
                <option value="chrome">Chrome</option>
                <option value="edge">Edge</option>
                <option value="brave">Brave</option>
              </select>
            </label>
            <label className="block text-sm">cookies.txt path
              <input className="field mt-1 font-mono !text-xs" value={s.cookies_file} onChange={(e) => patch({ cookies_file: e.target.value })} />
            </label>
          </fieldset>
          <label className="block text-sm font-semibold">File name pattern
            <input className="field mt-1 font-mono !text-xs" value={s.filename_template} onChange={(e) => patch({ filename_template: e.target.value })} />
          </label>
          <button className="btn btn-primary w-full">Save settings</button>
          {health && (
            <p className="text-xs text-soft">
              yt-dlp {health.ytdlp}; gallery-dl {health.gallerydl ?? "missing"}; ffmpeg {health.ffmpeg ? "found" : "missing"}
            </p>
          )}
        </form>
      )}
    </dialog>
  );
}
