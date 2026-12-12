import type {
  CreateResult, ExtensionManifest, Health, Job, NetworkInfo, Probe, Quality, RemoteInfo, Run, Settings,
} from "../domain/types";
import type { Api, EventHandlers } from "../ports";

export interface HttpApiOptions {
  /** "" on the PC (same origin); "http://100.x.y.z:8787" in the phone app. */
  baseUrl?: string;
  /** Pairing code, sent as a bearer token (and as ?key= where headers cannot be set). */
  code?: string;
  /** This device's link cost, sent so the PC can apply the data saver. */
  clientNetwork?: () => string;
  timeoutMs?: number;
}

/** The backend over HTTP. Works same-origin on the PC and cross-origin from the phone app. */
export class HttpApi implements Api {
  private base: string;
  private code: string;
  private clientNetwork: () => string;
  private timeoutMs: number;

  constructor(opts: HttpApiOptions = {}) {
    this.base = (opts.baseUrl ?? "").replace(/\/+$/, "");
    this.code = opts.code ?? "";
    this.clientNetwork = opts.clientNetwork ?? (() => "");
    this.timeoutMs = opts.timeoutMs ?? 20000;
  }

  private headers(json: boolean): Record<string, string> {
    const h: Record<string, string> = { ...this.authHeaders() };
    const net = this.clientNetwork();
    if (net) h["X-Client-Network"] = net;
    if (json) h["Content-Type"] = "application/json";
    return h;
  }

  private async req<T>(path: string, init: RequestInit = {}, json = false): Promise<T> {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), this.timeoutMs);
    let r: Response;
    try {
      r = await fetch(`${this.base}/api${path}`, { ...init, headers: { ...this.headers(json), ...(init.headers as object) }, signal: ctrl.signal });
    } catch (e) {
      throw new Error(ctrl.signal.aborted ? "The PC did not answer in time" : this.base ? "Cannot reach the PC" : String(e));
    } finally {
      clearTimeout(timer);
    }
    // Deleting something that is already gone (cleared on the other device) is fine.
    if (r.status === 404 && init.method === "DELETE") return undefined as T;
    if (!r.ok) {
      let msg: unknown = `${r.status} ${r.statusText}`;
      try { const b = await r.json(); msg = b.detail ?? b.error ?? msg; } catch { /* keep status text */ }
      throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    }
    return r.status === 204 ? (undefined as T) : r.json();
  }
  private send<T>(method: string, path: string, body?: unknown) {
    return this.req<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) }, true);
  }

  // MediaUrls
  authHeaders = (): Record<string, string> => (this.code ? { Authorization: `Bearer ${this.code}` } : {});
  url = (path: string) => {
    if (!path.startsWith("/")) return path; // a CDN thumbnail or a data: URL
    const full = `${this.base}${path}`;
    return this.code ? `${full}${full.includes("?") ? "&" : "?"}key=${encodeURIComponent(this.code)}` : full;
  };

  health = () => this.req<Health>("/health");
  listJobs = () => this.req<Job[]>("/jobs");
  createJobs = (urls: string[], quality: Quality) => this.send<CreateResult>("POST", "/jobs", { urls, quality });
  uploadList(file: File, quality: Quality) {
    const form = new FormData();
    form.append("file", file);
    form.append("quality", quality);
    return this.req<CreateResult>("/jobs/upload", { method: "POST", body: form });
  }
  cancel = (id: string) => this.send("POST", `/jobs/${id}/cancel`);
  retry = (id: string) => this.send("POST", `/jobs/${id}/retry`);
  remove = (id: string) => this.send<void>("DELETE", `/jobs/${id}`);
  clearFinished = () => this.send<void>("DELETE", "/jobs?finished=true");
  openFolder = (id: string) => this.send<void>("POST", `/jobs/${id}/open-folder`);
  zipUrl = (ids: string[]) => this.url(ids.length === 1 ? `/api/jobs/${ids[0]}/zip` : `/api/zip?job_ids=${ids.join(",")}`);
  delivered = (jobId: string, itemId: string) => this.send<Job>("POST", `/jobs/${jobId}/items/${itemId}/delivered`);

  probe = (url: string) => this.send<Probe>("POST", "/probe", { url });

  getSettings = () => this.req<Settings>("/settings");
  saveSettings = (s: Settings) => this.send<Settings>("PUT", "/settings", s);

  network = () => this.req<NetworkInfo>("/network");
  remoteInfo = () => this.req<RemoteInfo>("/remote");
  rotateCode = () => this.send<{ code: string }>("POST", "/remote/rotate");

  listExtensions = () => this.req<ExtensionManifest[]>("/extensions");
  startRun = (extId: string, params: Record<string, unknown>) => this.send<Run>("POST", `/extensions/${extId}/runs`, { params });
  listRuns = () => this.req<Run[]>("/runs");
  cancelRun = (id: string) => this.send("POST", `/runs/${id}/cancel`);
  removeRun = (id: string) => this.send<void>("DELETE", `/runs/${id}`);
  openRunFolder = (id: string) => this.send<void>("POST", `/runs/${id}/open-folder`);
  artifactUrl = (runId: string, index: number) => this.url(`/api/runs/${runId}/artifacts/${index}`);

  subscribe(h: EventHandlers) {
    const es = new EventSource(this.url("/api/events"));
    es.onopen = () => h.onConnection(true);
    es.onerror = () => h.onConnection(false); // EventSource reconnects by itself
    es.addEventListener("job", (e) => h.onJob(JSON.parse((e as MessageEvent).data)));
    es.addEventListener("run", (e) => h.onRun(JSON.parse((e as MessageEvent).data)));
    es.addEventListener("removed", (e) => h.onRemoved(JSON.parse((e as MessageEvent).data)));
    return () => es.close();
  }
}
