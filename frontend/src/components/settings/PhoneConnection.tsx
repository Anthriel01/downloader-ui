import { useState } from "react";
import { useServices } from "../../state/context";
import { autoSaveEnabled, setAutoSave } from "../../state/usePhoneSync";

/** In the phone app: the paired PC, auto-save, and forgetting the PC. */
export function PhoneConnection({ address }: { address: string }) {
  const { unpair, device } = useServices();
  const [auto, setAuto] = useState(autoSaveEnabled);
  return (
    <fieldset className="space-y-3 rounded-xl border border-edge p-3">
      <legend className="px-1 text-sm font-semibold">This phone</legend>
      <p className="text-sm">Paired with <span className="font-mono">{address}</span></p>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" className="size-4 accent-[var(--accent)]" checked={auto}
          onChange={(e) => { setAuto(e.target.checked); setAutoSave(e.target.checked); }} />
        Save finished files to the phone by themselves (big ones on mobile data still ask)
      </label>
      <div className="flex flex-wrap gap-2">
        {device.vpn && <button type="button" className="btn" onClick={() => void device.vpn!.open()}>Open Tailscale</button>}
        {unpair && <button type="button" className="btn" onClick={() => { if (confirm("Forget this PC?")) unpair(); }}>Pair again</button>}
      </div>
    </fieldset>
  );
}
