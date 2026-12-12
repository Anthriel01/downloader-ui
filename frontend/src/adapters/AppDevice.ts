import { registerPlugin, type PluginListenerHandle } from "@capacitor/core";
import type { LinkCost } from "../domain/types";
import type { Device, FileSaver, NetworkSensor, SaveRequest, SaveState, ShareInbox, VpnHelper } from "../ports/device";

/** Native side: mobile/android/app/src/main/java/.../DownloaderBridgePlugin.java */
interface DownloaderBridge {
  networkCost(): Promise<{ metered: boolean; connected: boolean; type: string; vpn: boolean }>;
  save(req: SaveRequest): Promise<{ id: string }>;
  states(o: { ids: string[] }): Promise<{ states: Record<string, SaveState> }>;
  takeShared(): Promise<{ text: string | null }>;
  openTailscale(): Promise<void>;
  addListener(event: "networkChange", fn: () => void): Promise<PluginListenerHandle>;
  addListener(event: "shared", fn: (e: { text: string }) => void): Promise<PluginListenerHandle>;
}

const bridge = registerPlugin<DownloaderBridge>("DownloaderBridge");

const listen = (attach: () => Promise<PluginListenerHandle>) => {
  const handle = attach();
  return () => { void handle.then((h) => h.remove()); };
};

class AppNetworkSensor implements NetworkSensor {
  async cost(): Promise<LinkCost> {
    try {
      const n = await bridge.networkCost();
      return !n.connected ? "unknown" : n.metered ? "metered" : "free";
    } catch { return "unknown"; }
  }
  onChange(fn: () => void) { return listen(() => bridge.addListener("networkChange", fn)); }
}

class AppFileSaver implements FileSaver {
  async save(req: SaveRequest) { return (await bridge.save(req)).id; }
  async states(ids: string[]) { return ids.length ? (await bridge.states({ ids })).states : {}; }
}

class AppShareInbox implements ShareInbox {
  onShared(fn: (text: string) => void) {
    void bridge.takeShared().then((r) => { if (r.text) fn(r.text); });
    return listen(() => bridge.addListener("shared", (e) => fn(e.text)));
  }
}

class AppVpnHelper implements VpnHelper {
  async active() { try { return (await bridge.networkCost()).vpn; } catch { return null; } }
  async open() { await bridge.openTailscale(); }
}

export const appDevice = (): Device => ({
  kind: "app",
  network: new AppNetworkSensor(),
  saver: new AppFileSaver(),
  inbox: new AppShareInbox(),
  vpn: new AppVpnHelper(),
});
