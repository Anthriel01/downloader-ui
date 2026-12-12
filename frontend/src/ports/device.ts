import type { LinkCost, Quality } from "../domain/types";

/** What the device the UI runs on can do. The PC browser and the Android app implement it differently. */
export interface NetworkSensor {
  /** Is this device on a metered link (mobile data, a metered Wi-Fi)? */
  cost(): Promise<LinkCost>;
  /** Called when the device changes network. Returns an unsubscribe function. */
  onChange(fn: () => void): () => void;
}

export interface SaveRequest { url: string; filename: string; mime?: string; headers: Record<string, string> }
export type SaveState = "pending" | "running" | "done" | "failed";
export interface FileSaver {
  /** Hand the file to the system downloader (resumes on drop, keeps going when the app closes). */
  save(req: SaveRequest): Promise<string>;
  states(ids: string[]): Promise<Record<string, SaveState>>;
}

export interface ShareInbox {
  /** Text shared to the app (Android share sheet). Fires once for a pending share at start. */
  onShared(fn: (text: string) => void): () => void;
}

export interface VpnHelper {
  /** Is a VPN (Tailscale) connected on this device? null when unknown. */
  active(): Promise<boolean | null>;
  /** Open the Tailscale app so the user can switch it on. */
  open(): Promise<void>;
}

export interface Device {
  kind: "web" | "app";
  network: NetworkSensor;
  /** Only in the app: files go to the phone's Downloads / gallery. */
  saver?: FileSaver;
  inbox?: ShareInbox;
  vpn?: VpnHelper;
}

/** Links shared while the PC is unreachable wait here and are sent when it comes back. */
export interface PendingLink { id: string; text: string; quality: Quality; added_at: string }
export interface PendingQueue {
  list(): PendingLink[];
  add(text: string, quality: Quality): PendingLink;
  remove(id: string): void;
}

/** Where the PC is and the pairing code. */
export interface Connection { baseUrl: string; code: string }
export interface ConnectionStore {
  get(): Connection | null;
  set(c: Connection): void;
  clear(): void;
}

/** Files handed to the system downloader. A record stays after delivery, so a file is never saved twice. */
export interface SavedFile { saveId: string; jobId: string; itemId: string; delivered?: boolean }
export interface SavedFiles {
  /** Saved but not yet reported to the PC. */
  waiting(): SavedFile[];
  add(f: SavedFile): void;
  markDelivered(itemId: string): void;
  /** Forget a failed save so it can be tried again. */
  remove(itemId: string): void;
  has(itemId: string): boolean;
}
