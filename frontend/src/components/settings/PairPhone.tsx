import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import type { RemoteInfo } from "../../domain/types";
import { useAction, useServices } from "../../state/context";

/** On the PC: what to type into the phone app. */
export function PairPhone() {
  const { api, notify } = useServices();
  const act = useAction();
  const [info, setInfo] = useState<RemoteInfo | null>(null);
  useEffect(() => { void act(async () => setInfo(await api.remoteInfo())); }, [api, act]);
  if (!info) return null;
  const address = info.addresses.find((a) => !a.includes(":"));
  const rotate = () => act(async () => {
    if (!confirm("Paired phones stop working until you type the new code. Continue?")) return;
    const { code } = await api.rotateCode();
    setInfo({ ...info, code });
    notify("New pairing code", "good");
  });

  return (
    <fieldset id="pair" className="space-y-2 rounded-xl border border-edge p-3">
      <legend className="px-1 text-sm font-semibold">Phone</legend>
      {!info.enabled ? (
        <p className="text-xs text-soft">Start <b>phone-mode.bat</b> instead of start.bat to use the app from your phone.</p>
      ) : info.vpn !== "up" || !address ? (
        <p className="text-xs text-warn">
          {info.vpn === "missing" ? "Tailscale is not installed on this PC." : "Tailscale is not connected on this PC."} Phones cannot reach it.
        </p>
      ) : (
        <>
          <p className="text-xs text-soft">In the phone app, enter:</p>
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
            <dt className="text-soft">PC address</dt>
            <dd className="select-all font-mono">{address}:{info.port}</dd>
            {info.dns_name && <><dt className="text-soft">or</dt><dd className="select-all break-all font-mono text-xs">{info.dns_name}:{info.port}</dd></>}
            <dt className="text-soft">Code</dt>
            <dd className="select-all font-mono text-lg tracking-widest">{info.code.match(/.{1,4}/g)?.join(" ")}</dd>
          </dl>
        </>
      )}
      <button type="button" className="btn !min-h-8 !text-xs" onClick={() => void rotate()}><RefreshCw size={13} /> New code</button>
    </fieldset>
  );
}
