import type { LinkCost, NetworkInfo } from "../domain/types";
import type { NetworkApi } from "../ports";
import type { NetworkSensor } from "../ports/device";

export interface NetworkState { info: NetworkInfo | null; device: LinkCost }

const POLL_MS = 30_000;

/** This device's link + what the PC says (its link, the VPN path, the data policy). No React here. */
export class NetworkStore {
  private state: NetworkState = { info: null, device: "unknown" };
  private listeners = new Set<() => void>();
  private api: NetworkApi | null = null;
  private sensor: NetworkSensor;

  constructor(sensor: NetworkSensor) { this.sensor = sensor; }

  /** The API is created after the store (it reads ``header``), so it is attached here. */
  attach(api: NetworkApi) { this.api = api; }

  getSnapshot = () => this.state;
  subscribe = (fn: () => void) => { this.listeners.add(fn); return () => { this.listeners.delete(fn); }; };

  /** Sent as ``X-Client-Network`` with every request. */
  header = () => (this.state.device === "metered" ? "metered" : this.state.device === "free" ? "wifi" : "");

  start() {
    const stopSensor = this.sensor.onChange(() => void this.refresh());
    const timer = setInterval(() => void this.refresh(), POLL_MS);
    void this.refresh();
    return () => { stopSensor(); clearInterval(timer); };
  }

  async refresh() {
    const device = await this.sensor.cost();
    this.set({ device });
    if (!this.api) return;
    try { this.set({ info: await this.api.network() }); } catch { /* PC unreachable: keep the last answer */ }
  }

  private set(patch: Partial<NetworkState>) {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((fn) => fn());
  }
}
