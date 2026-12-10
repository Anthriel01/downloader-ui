import { Archive, ExternalLink, FolderOpen, RotateCw, Square, Trash2 } from "lucide-react";
import { formatEta, formatSpeed, hostOf } from "../domain/format";
import { isActive, type Job } from "../domain/types";
import { useAction, useServices } from "../state/context";
import { FrameStrip } from "./FrameStrip";
import { ProgressBar, STATUS_LABEL, STATUS_TEXT } from "./ProgressBar";

export function JobCard({ job }: { job: Job }) {
  const { api, store } = useServices();
  const act = useAction();
  const active = isActive(job);
  const doneCount = job.items.filter((i) => i.status === "done").length;
  const failedItem = job.items.find((i) => i.status === "failed");
  const message = job.error || failedItem?.error;
  const remove = () => act(async () => { await api.remove(job.id); store.dropJobs((j) => j.id === job.id); });

  return (
    <article className="rounded-xl border border-edge bg-sheet p-3 sm:p-4">
      <header className="flex flex-wrap items-start gap-x-3 gap-y-1">
        <div className="min-w-0 flex-1 basis-60">
          <h3 className="truncate text-lg font-semibold">{job.title || hostOf(job.url)}</h3>
          <a href={job.url} target="_blank" rel="noreferrer"
            className="inline-flex max-w-full items-center gap-1 text-xs text-soft hover:text-blue">
            <span className="truncate">{job.uploader ? `${job.uploader} on ${job.platform ?? hostOf(job.url)}` : job.url}</span>
            <ExternalLink size={11} className="shrink-0" />
          </a>
        </div>
        <div className="flex items-center">
          {doneCount > 0 && (
            <>
              <a className="icon-btn" href={api.zipUrl([job.id])} download aria-label="Download as ZIP" title="Download as ZIP">
                <Archive size={17} />
              </a>
              <button className="icon-btn" aria-label="Open folder" title="Open folder" onClick={() => void act(() => api.openFolder(job.id))}>
                <FolderOpen size={17} />
              </button>
            </>
          )}
          {active ? (
            <button className="icon-btn" aria-label="Stop" title="Stop" onClick={() => void act(() => api.cancel(job.id))}>
              <Square size={16} />
            </button>
          ) : (
            <>
              {(job.status !== "done" || failedItem) && (
                <button className="icon-btn" aria-label="Try again" title="Try again" onClick={() => void act(() => api.retry(job.id))}>
                  <RotateCw size={17} />
                </button>
              )}
              <button className="icon-btn" aria-label="Remove from list" title="Remove from list" onClick={() => void remove()}>
                <Trash2 size={17} />
              </button>
            </>
          )}
        </div>
      </header>

      <div className="mt-2">
        <ProgressBar value={job.progress} status={job.status} />
        <p className="mt-1.5 flex flex-wrap gap-x-3 text-xs">
          <span className={`font-semibold ${STATUS_TEXT[job.status]}`}>
            {STATUS_LABEL[job.status]}{active && job.progress > 0 ? ` ${Math.round(job.progress)}%` : ""}
          </span>
          {job.items.length > 0 && <span className="text-soft">{doneCount} of {job.items.length} files</span>}
          {job.status === "downloading" && <span className="text-soft">{formatSpeed(job.speed_bps)} {formatEta(job.eta_s)}</span>}
        </p>
      </div>

      {message && <p className="mt-2 rounded-lg border border-bad/40 px-3 py-2 text-sm text-bad">{message}</p>}
      {job.items.length > 0 && <div className="mt-3"><FrameStrip items={job.items} /></div>}
    </article>
  );
}
