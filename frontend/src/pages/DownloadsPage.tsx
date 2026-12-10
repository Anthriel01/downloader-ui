import { useMemo, useState } from "react";
import { Archive, Search, Trash2 } from "lucide-react";
import { IntakePanel } from "../components/IntakePanel";
import { JobCard } from "../components/JobCard";
import { isActive, type Job } from "../domain/types";
import { useAction, useLive, useServices } from "../state/context";

const FILTERS: { id: string; label: string; match: (j: Job) => boolean }[] = [
  { id: "all", label: "All", match: () => true },
  { id: "active", label: "In progress", match: isActive },
  { id: "done", label: "Done", match: (j) => j.status === "done" },
  { id: "failed", label: "Failed", match: (j) => j.status === "failed" || j.status === "cancelled" },
];

export function DownloadsPage() {
  const { api, store } = useServices();
  const { jobs } = useLive();
  const act = useAction();
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");

  const visible = useMemo(() => {
    const match = FILTERS.find((f) => f.id === filter)!.match;
    const q = query.trim().toLowerCase();
    return jobs.filter((j) => match(j) && (!q || `${j.title ?? ""} ${j.url} ${j.uploader ?? ""}`.toLowerCase().includes(q)));
  }, [jobs, filter, query]);

  const ready = jobs.filter((j) => j.items.some((i) => i.status === "done"));
  const finished = jobs.filter((j) => !isActive(j)).length;
  // Overall progress covers only batches that still have work, not the whole history.
  const activeBatches = new Set(jobs.filter(isActive).map((j) => j.batch_id));
  const current = jobs.filter((j) => activeBatches.has(j.batch_id));
  const done = current.filter((j) => !isActive(j)).length;
  const overall = current.length ? current.reduce((s, j) => s + (isActive(j) ? j.progress : 100), 0) / current.length : 0;
  const clear = () => act(async () => { await api.clearFinished(); store.dropJobs((j) => !isActive(j)); });

  return (
    <div className="space-y-4">
      <IntakePanel />
      {jobs.length === 0 ? (
        <p className="py-10 text-center text-soft">Nothing downloaded yet. Paste a link above to start.</p>
      ) : (
        <>
          {current.length > 0 && (
            <div aria-label="Overall progress" className="rounded-xl bg-ink px-4 py-3 text-sheet">
              <div className="mb-2 flex justify-between text-sm font-medium">
                <span>{done} of {current.length} links finished</span><span>{Math.round(overall)}%</span>
              </div>
              <div className="h-2 overflow-hidden rounded-full bg-sheet/25">
                <div className="working h-full rounded-full bg-sheet transition-[width] duration-500" style={{ width: `${Math.max(2, overall)}%` }} />
              </div>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <div role="tablist" aria-label="Filter downloads" className="flex flex-wrap gap-1">
              {FILTERS.map((f) => (
                <button key={f.id} role="tab" aria-selected={filter === f.id} onClick={() => setFilter(f.id)}
                  className={`rounded-full px-3 py-1.5 text-sm font-medium ${filter === f.id ? "bg-ink text-sheet" : "text-soft hover:bg-sheet"}`}>
                  {f.label} <span className="opacity-60">{jobs.filter(f.match).length}</span>
                </button>
              ))}
            </div>
            <label className="relative ml-auto w-full sm:w-52">
              <Search size={15} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-soft" />
              <input className="field !pl-8" placeholder="Search" aria-label="Search downloads" value={query} onChange={(e) => setQuery(e.target.value)} />
            </label>
            {ready.length > 0 && (
              <a className="btn" href={api.zipUrl(ready.map((j) => j.id))} download><Archive size={16} /> ZIP everything</a>
            )}
            {finished > 0 && (
              <button className="btn" onClick={() => void clear()}><Trash2 size={16} /> Clear finished</button>
            )}
          </div>
          <div className="space-y-3">
            {visible.map((j) => <JobCard key={j.id} job={j} />)}
            {visible.length === 0 && <p className="py-8 text-center text-soft">No downloads match this view.</p>}
          </div>
        </>
      )}
    </div>
  );
}
