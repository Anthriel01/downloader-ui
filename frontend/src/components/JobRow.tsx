import { Archive, ChevronDown, CircleStop, Download, ExternalLink, FolderOpen, Link2, RotateCw, Scissors, Trash2 } from "lucide-react";
import { formatEta, formatSpeed, hostOf } from "../domain/format";
import { isActive, type Job } from "../domain/types";
import { useAction, useServices } from "../state/context";
import { useCutter } from "../state/cutter";
import { FrameGrid, Preview } from "./FrameStrip";
import { SaveButton } from "./SaveButton";
import { ProgressBar, STATUS_LABEL, STATUS_TEXT } from "./ProgressBar";

/** One line per link; files and secondary actions live behind the expander. */
export function JobRow({ job, open, onToggle }: { job: Job; open: boolean; onToggle: () => void }) {
  const { api, store, device } = useServices();
  const act = useAction();
  const cut = useCutter();
  const active = isActive(job);
  const done = job.items.filter((i) => i.status === "done");
  const failedItem = job.items.find((i) => i.status === "failed");
  const failedCount = job.items.filter((i) => i.status === "failed").length;
  const message = job.error || (failedItem && `${failedCount} of ${job.items.length} files failed: ${failedItem.error ?? "unknown error"}`);
  const name = job.title || job.url.replace(/^https?:\/\/(www\.)?/, "");
  const files = job.items.length;
  // A one-file link can be cut straight from its row; carousels use the per-file button.
  const only = files === 1 && done[0]?.download_url && done[0].kind !== "image" ? done[0] : null;
  const remove = () => act(async () => { await api.remove(job.id); store.dropJobs((j) => j.id === job.id); });

  return (
    <li>
      <div className="flex items-center gap-2 py-2">
        <button onClick={onToggle} aria-expanded={open} className="flex min-w-0 flex-1 items-center gap-3 rounded-lg text-left">
          {job.items[0]
            ? <Preview item={job.items[0]} className="size-11 rounded-lg" />
            : <span className="grid size-11 shrink-0 place-items-center rounded-lg bg-raise text-soft"><Link2 size={17} /></span>}
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm font-medium">{name}</span>
            <span className="block truncate text-xs text-soft">
              {active || job.status !== "done"
                ? <span className={STATUS_TEXT[job.status]}>{STATUS_LABEL[job.status]}{active && job.progress > 0 ? ` ${Math.floor(job.progress)}%` : ""}</span>
                : hostOf(job.url)}
              {job.status === "downloading" && ` ${formatSpeed(job.speed_bps)} ${formatEta(job.eta_s)}`}
              {job.status === "done" && files > 1 && `, ${done.length} of ${files} files`}
              {job.status === "done" && failedCount > 0 && <span className="text-warn">, {failedCount} failed</span>}
              {job.status === "done" && files === 0 && <span className="text-warn">, no media found</span>}
              {job.status === "failed" && message && `: ${message}`}
            </span>
            {active && <span className="mt-1.5 block"><ProgressBar value={job.progress} status={job.status} /></span>}
          </span>
          <ChevronDown size={15} className={`shrink-0 text-soft ${open ? "rotate-180" : ""}`} />
        </button>
        <span className="grid w-11 shrink-0 place-items-center">
          {only && !active && (
            <button className="icon-btn" aria-label="Cut" title="Cut" onClick={() => cut({
              kind: "item", jobId: job.id, itemId: only.id, src: api.url(only.download_url!), title: name,
              duration: only.duration_s, media: only.kind === "audio" ? "audio" : "video",
            })}><Scissors size={16} /></button>
          )}
        </span>
        <span className="grid w-11 shrink-0 place-items-center">
        {active ? (
          <button className="icon-btn" aria-label="Stop" title="Stop" onClick={() => void act(() => api.cancel(job.id))}><CircleStop size={17} /></button>
        ) : job.status !== "done" ? (
          <button className="icon-btn" aria-label="Try again" title="Try again" onClick={() => void act(() => api.retry(job.id))}><RotateCw size={16} /></button>
        ) : done.length > 1 ? (
          <SaveButton className="icon-btn" path={`/api/jobs/${job.id}/zip`} filename={`${name}.zip`} label="Download as ZIP"
            size={done.reduce((n, i) => n + (i.size_bytes ?? 0), 0)}><Archive size={17} /></SaveButton>
        ) : done[0]?.download_url ? (
          <SaveButton className="icon-btn" path={done[0].download_url} filename={done[0].filename ?? name} label="Save file"
            item={{ job, item: done[0] }} size={done[0].size_bytes}><Download size={17} /></SaveButton>
        ) : done[0]?.delivered ? (
          <span className="text-xs text-good" title="Saved on the phone">Saved</span>
        ) : null}
        </span>
      </div>

      {open && (
        <div className="mb-3 space-y-3 rounded-xl border border-edge bg-sheet p-3">
          <p className="text-sm [overflow-wrap:anywhere]">{name}</p>
          {message && <p className="text-sm text-bad [overflow-wrap:anywhere]">{message}</p>}
          <div className="flex flex-wrap items-center gap-1">
            <a href={job.url} target="_blank" rel="noreferrer" className="mr-auto inline-flex min-w-0 items-center gap-1 text-xs text-soft hover:text-ink">
              <span className="truncate">{job.uploader ? `${job.uploader} on ${job.platform ?? hostOf(job.url)}` : job.url}</span>
              <ExternalLink size={11} className="shrink-0" />
            </a>
            {done.length > 0 && device.kind === "web" && (
              <button className="icon-btn" aria-label="Open folder" title="Open folder" onClick={() => void act(() => api.openFolder(job.id))}><FolderOpen size={16} /></button>
            )}
            {!active && failedItem && job.status === "done" && (
              <button className="icon-btn" aria-label="Retry failed files" title="Retry failed files" onClick={() => void act(() => api.retry(job.id))}><RotateCw size={16} /></button>
            )}
            {!active && (
              <button className="icon-btn" aria-label="Remove from list" title="Remove from list" onClick={() => void remove()}><Trash2 size={16} /></button>
            )}
          </div>
          {files > 0 && <FrameGrid items={job.items} job={job} />}
        </div>
      )}
    </li>
  );
}
