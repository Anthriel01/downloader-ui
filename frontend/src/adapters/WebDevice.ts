import type { LinkCost } from "../domain/types";
import type { Device, NetworkSensor } from "../ports/device";

interface NetInfo extends EventTarget { type?: string; saveData?: boolean }
const conn = () => (navigator as Navigator & { connection?: NetInfo }).connection;

/** Network Information API (Chromium). Firefox/Safari report "unknown". */
export class BrowserNetworkSensor implements NetworkSensor {
  async cost(): Promise<LinkCost> {
    const c = conn();
    if (!c) return "unknown";
    if (c.saveData || c.type === "cellular") return "metered";
    if (c.type === "wifi" || c.type === "ethernet") return "free";
    return "unknown";
  }
  onChange(fn: () => void) {
    const c = conn();
    c?.addEventListener("change", fn);
    return () => c?.removeEventListener("change", fn);
  }
}

/** The PC's browser: files are saved by the browser itself, no inbox, no VPN helper. */
export const webDevice = (): Device => ({ kind: "web", network: new BrowserNetworkSensor() });
