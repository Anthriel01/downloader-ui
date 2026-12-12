import type { Settings } from "../../domain/types";
import { useNetwork } from "../../state/context";
import { describe } from "../NetworkBadge";

/** Data saver settings. They apply to the PC's downloads and to files sent to the phone. */
export function DataSaverFields({ s, patch }: { s: Settings; patch: (p: Partial<Settings>) => void }) {
  const { info } = useNetwork();
  return (
    <fieldset className="space-y-3 rounded-xl border border-edge p-3">
      <legend className="px-1 text-sm font-semibold">Data saver</legend>
      <p className="text-xs text-soft">
        Auto turns it on whenever the PC or the phone is on a metered link: mobile data, a hotspot, or a Wi-Fi you
        marked as metered in Windows. It never blocks a download; big ones ask first.
      </p>
      <label className="block text-sm">Mode
        <select className="field mt-1" value={s.data_saver} onChange={(e) => patch({ data_saver: e.target.value as Settings["data_saver"] })}>
          <option value="auto">Auto</option>
          <option value="on">Always on</option>
          <option value="off">Off</option>
        </select>
      </label>
      <label className="block text-sm">Highest quality while it is on
        <select className="field mt-1" value={s.saver_quality} onChange={(e) => patch({ saver_quality: e.target.value as Settings["saver_quality"] })}>
          <option value="1080p">1080p</option>
          <option value="720p">720p</option>
          <option value="480p">480p</option>
          <option value="audio">Audio only</option>
        </select>
      </label>
      <label className="block text-sm">Ask before files bigger than (MB, 0 = never ask)
        <input type="number" min={0} max={100000} step={10} className="field mt-1" value={s.confirm_above_mb}
          onChange={(e) => patch({ confirm_above_mb: Math.max(0, Math.round(Number(e.target.value) || 0)) })} />
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" className="size-4 accent-[var(--accent)]" checked={s.keep_after_delivery}
          onChange={(e) => patch({ keep_after_delivery: e.target.checked })} />
        Keep the PC copy after the phone saved a file
      </label>
      {info && <p className="text-xs text-soft">Now: {describe(info)}</p>}
    </fieldset>
  );
}
