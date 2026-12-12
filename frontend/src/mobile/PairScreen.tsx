import { useState } from "react";
import logo from "../../../assets/logo.jpg";
import { HttpApi } from "../adapters/HttpApi";
import type { Connection, Device } from "../ports/device";

/** First start of the phone app: where the PC is and the pairing code (shown in the PC's Settings). */
export function PairScreen({ device, onPaired }: { device: Device; onPaired: (c: Connection) => void }) {
  const [address, setAddress] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const pair = async () => {
    const baseUrl = toBaseUrl(address);
    if (!baseUrl) return setError("Type the PC address from its Settings, e.g. 100.86.1.2:8787");
    const conn = { baseUrl, code: code.replace(/[^a-z0-9]/gi, "").toUpperCase() };
    setBusy(true);
    setError(null);
    try {
      await new HttpApi({ ...conn, timeoutMs: 8000 }).network(); // needs a valid code
      onPaired(conn);
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      // Only a Tailscale address (100.64.0.0/10) needs Tailscale; a home network address does not.
      const tailnet = /^https?:\/\/100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\./.test(baseUrl) || baseUrl.includes(".ts.net");
      const vpn = tailnet ? await device.vpn?.active() : undefined;
      setError(vpn === false ? "Tailscale is off on this phone. Switch it on and try again." : msg);
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center gap-5 px-5 py-[max(2rem,env(safe-area-inset-top))]">
      <div className="text-center">
        <img src={logo} alt="" width={128} height={128} className="mx-auto size-32" />
        <h1 className="mt-2 text-3xl font-bold">Pair with your PC</h1>
        <p className="mt-1 text-sm text-soft">
          On the PC, start <b>phone-mode.bat</b> and open Settings from its tray icon. Both devices need Tailscale.
        </p>
      </div>
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); void pair(); }}>
        <label className="block text-sm font-semibold">PC address
          <input className="field mt-1 font-mono" inputMode="url" autoCapitalize="off" autoCorrect="off" spellCheck={false}
            placeholder="100.86.1.2:8787" value={address} onChange={(e) => setAddress(e.target.value)} />
        </label>
        <label className="block text-sm font-semibold">Code
          <input className="field mt-1 font-mono tracking-widest" autoCapitalize="characters" autoCorrect="off" spellCheck={false}
            placeholder="ABCD EFGH JKLM" value={code} onChange={(e) => setCode(e.target.value)} />
        </label>
        {error && <p role="alert" className="text-sm text-bad">{error}</p>}
        <button className="btn btn-primary w-full" disabled={busy || !address || !code}>{busy ? "Checking…" : "Pair"}</button>
        {device.vpn && <button type="button" className="btn w-full" onClick={() => void device.vpn!.open()}>Open Tailscale</button>}
      </form>
    </main>
  );
}

/** "100.1.2.3:8787", "pc.tail.ts.net", "http://..." -> "http://host:8787". */
export function toBaseUrl(input: string): string | null {
  let v = input.trim().replace(/\/+$/, "");
  if (!v) return null;
  if (!/^https?:\/\//i.test(v)) v = `http://${v}`;
  try {
    const u = new URL(v);
    if (!u.hostname) return null;
    return `${u.protocol}//${u.hostname.includes(":") ? `[${u.hostname}]` : u.hostname}:${u.port || "8787"}`;
  } catch { return null; }
}
