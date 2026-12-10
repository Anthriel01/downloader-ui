import type { CreateResult, ExtensionManifest, Health, Job, Probe, Quality, Run, Settings } from "../domain/types";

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
  onConnection(connected: boolean): void;
}
export interface EventsApi {
  /** Returns an unsubscribe function. */
  subscribe(handlers: EventHandlers): () => void;
}
export type Api = JobsApi & SettingsApi & ExtensionsApi & EventsApi & ProbeApi;
