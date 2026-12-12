import type {
  CreateResult, ExtensionManifest, Health, Job, NetworkInfo, Probe, Quality, RemoteInfo, Run, Settings,
} from "../domain/types";

/** Small ports (ISP). UI code depends on these, adapters implement them (DIP). */
export interface JobsApi {
  listJobs(): Promise<Job[]>;
  createJobs(urls: string[], quality: Quality): Promise<CreateResult>;
  uploadList(file: File, quality: Quality): Promise<CreateResult>;
  cancel(id: string): Promise<unknown>;
  retry(id: string): Promise<unknown>;
  remove(id: string): Promise<void>;
  clearFinished(): Promise<void>;
  openFolder(id: string): Promise<void>;
  zipUrl(jobIds: string[]): string;
}
export interface SettingsApi {
  health(): Promise<Health>;
  getSettings(): Promise<Settings>;
  saveSettings(s: Settings): Promise<Settings>;
}
export interface ExtensionsApi {
  listExtensions(): Promise<ExtensionManifest[]>;
  startRun(extId: string, params: Record<string, unknown>): Promise<Run>;
  listRuns(): Promise<Run[]>;
  cancelRun(id: string): Promise<unknown>;
  removeRun(id: string): Promise<void>;
  openRunFolder(id: string): Promise<void>;
  artifactUrl(runId: string, index: number): string;
}
export interface ProbeApi {
  /** Title and length of the media behind a link, without downloading it. */
  probe(url: string): Promise<Probe>;
}
export interface EventHandlers {
  onJob(job: Job): void;
  onRun(run: Run): void;
  /** Jobs or runs deleted on any device. */
  onRemoved(e: { kind: "job" | "run"; ids: string[] }): void;
  onConnection(connected: boolean): void;
}
export interface EventsApi {
  /** Returns an unsubscribe function. */
  subscribe(handlers: EventHandlers): () => void;
}
export interface NetworkApi {
  /** Both links (PC, this device), the VPN path and the resulting data policy. */
  network(): Promise<NetworkInfo>;
}
export interface RemoteApi {
  /** Phone pairing details; only answered on the PC itself. */
  remoteInfo(): Promise<RemoteInfo>;
  rotateCode(): Promise<{ code: string }>;
}
export interface DeliveryApi {
  /** Tell the PC a phone saved this file (the PC drops its copy unless Settings keep it). */
  delivered(jobId: string, itemId: string): Promise<Job>;
}
export interface MediaUrls {
  /** A server path such as an item's download_url, made loadable from this device (base + key). */
  url(path: string): string;
  /** Headers a native downloader must send for ``url`` (the pairing code). */
  authHeaders(): Record<string, string>;
}
export type Api = JobsApi & SettingsApi & ExtensionsApi & EventsApi & ProbeApi & NetworkApi & RemoteApi &
  DeliveryApi & MediaUrls;
