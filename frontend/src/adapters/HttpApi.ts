import type { CreateResult, ExtensionManifest, Health, Job, Probe, Quality, Run, Settings } from "../domain/types";
import type { Api, EventHandlers } from "../ports";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, init);
  if (!r.ok) {
    let msg: unknown = `${r.status} ${r.statusText}`;
    try { const b = await r.json(); msg = b.detail ?? b.error ?? msg; } catch { /* keep status text */ }
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return r.status === 204 ? (undefined as T) : r.json();
}
const send = (method: string, body?: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: body === undefined ? undefined : JSON.stringify(body),
});

export class HttpApi implements Api {
  health = () => req<Health>("/health");
  listJobs = () => req<Job[]>("/jobs");
  createJobs = (urls: string[], quality: Quality) => req<CreateResult>("/jobs", send("POST", { urls, quality }));
  uploadList(file: File, quality: Quality) {
    const form = new FormData();
    form.append("file", file);
    form.append("quality", quality);
    return req<CreateResult>("/jobs/upload", { method: "POST", body: form });
  }
  cancel = (id: string) => req(`/jobs/${id}/cancel`, send("POST"));
  retry = (id: string) => req(`/jobs/${id}/retry`, send("POST"));
  remove = (id: string) => req<void>(`/jobs/${id}`, send("DELETE"));
  clearFinished = () => req<void>("/jobs?finished=true", send("DELETE"));
  openFolder = (id: string) => req<void>(`/jobs/${id}/open-folder`, send("POST"));
  zipUrl = (ids: string[]) => (ids.length === 1 ? `/api/jobs/${ids[0]}/zip` : `/api/zip?job_ids=${ids.join(",")}`);

  probe = (url: string) => req<Probe>("/probe", send("POST", { url }));

  getSettings = () => req<Settings>("/settings");
  saveSettings = (s: Settings) => req<Settings>("/settings", send("PUT", s));

  listExtensions = () => req<ExtensionManifest[]>("/extensions");
  startRun = (extId: string, params: Record<string, unknown>) => req<Run>(`/extensions/${extId}/runs`, send("POST", { params }));
  listRuns = () => req<Run[]>("/runs");
  cancelRun = (id: string) => req(`/runs/${id}/cancel`, send("POST"));
  removeRun = (id: string) => req<void>(`/runs/${id}`, send("DELETE"));
  openRunFolder = (id: string) => req<void>(`/runs/${id}/open-folder`, send("POST"));
  artifactUrl = (runId: string, index: number) => `/api/runs/${runId}/artifacts/${index}`;

  subscribe(h: EventHandlers) {
    const es = new EventSource("/api/events");
    es.onopen = () => h.onConnection(true);
    es.onerror = () => h.onConnection(false); // EventSource reconnects by itself
    es.addEventListener("job", (e) => h.onJob(JSON.parse((e as MessageEvent).data)));
    es.addEventListener("run", (e) => h.onRun(JSON.parse((e as MessageEvent).data)));
    return () => es.close();
  }
}
