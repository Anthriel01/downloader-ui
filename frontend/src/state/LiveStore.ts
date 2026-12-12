import type { Job, Run } from "../domain/types";
import type { EventsApi, JobsApi, ExtensionsApi } from "../ports";

export interface LiveState { jobs: Job[]; runs: Run[]; connected: boolean }

const upsert = <T extends { id: string; created_at: string }>(list: T[], next: T): T[] => {
  const i = list.findIndex((x) => x.id === next.id);
  if (i >= 0) { const copy = list.slice(); copy[i] = next; return copy; }
  return [next, ...list].sort((a, b) => b.created_at.localeCompare(a.created_at));
};

/** Holds server state pushed over events. Knows nothing about React. */
export class LiveStore {
  private state: LiveState = { jobs: [], runs: [], connected: false };
  private listeners = new Set<() => void>();
  private api: EventsApi & JobsApi & ExtensionsApi;

  constructor(api: EventsApi & JobsApi & ExtensionsApi) { this.api = api; }

  getSnapshot = () => this.state;
  subscribe = (fn: () => void) => { this.listeners.add(fn); return () => { this.listeners.delete(fn); }; };

  start() {
    return this.api.subscribe({
      onJob: (job) => this.addJobs([job]),
      onRun: (run) => this.addRun(run),
      onRemoved: ({ kind, ids }) => {
        const gone = new Set(ids);
        if (kind === "job") this.dropJobs((j) => gone.has(j.id));
        else this.set({ runs: this.state.runs.filter((r) => !gone.has(r.id)) });
      },
      onConnection: (connected) => {
        this.set({ connected });
        if (connected) void this.resync();
      },
    });
  }
  /** After a reconnect, drop rows that no longer exist on the server. */
  async resync() {
    try {
      const [jobs, runs] = await Promise.all([this.api.listJobs(), this.api.listRuns()]);
      this.set({ jobs, runs });
    } catch { /* the stream will retry */ }
  }
  addJobs(jobs: Job[]) { this.set({ jobs: jobs.reduce(upsert, this.state.jobs) }); }
  addRun(run: Run) { this.set({ runs: upsert(this.state.runs, run) }); }
  dropJobs(match: (j: Job) => boolean) { this.set({ jobs: this.state.jobs.filter((j) => !match(j)) }); }
  dropRun(id: string) { this.set({ runs: this.state.runs.filter((r) => r.id !== id) }); }

  private set(patch: Partial<LiveState>) {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((fn) => fn());
  }
}
