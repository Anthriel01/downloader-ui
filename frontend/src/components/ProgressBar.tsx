import type { JobStatus, RunStatus } from "../domain/types";

const TONE: Record<JobStatus | RunStatus, string> = {
  queued: "bg-soft", resolving: "bg-warn", downloading: "bg-blue", processing: "bg-warn", running: "bg-blue",
  done: "bg-good", failed: "bg-bad", cancelled: "bg-edge",
};

export function ProgressBar({ value, status }: { value: number; status: JobStatus | RunStatus }) {
  const pct = status === "done" ? 100 : Math.max(0, Math.min(100, value));
  const busy = status === "resolving" || status === "processing" || status === "downloading" || status === "running";
  return (
    <div role="progressbar" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100} aria-label={status}
      className="h-1.5 overflow-hidden rounded-full bg-edge/50">
      <div className={`h-full rounded-full ${TONE[status]} ${busy ? "working" : ""} transition-[width] duration-300`}
        style={{ width: `${busy && pct < 3 ? 3 : pct}%` }} />
    </div>
  );
}

export const STATUS_LABEL: Record<JobStatus | RunStatus, string> = {
  queued: "Waiting", resolving: "Looking for media", downloading: "Downloading", processing: "Finishing up",
  running: "Running", done: "Done", failed: "Failed", cancelled: "Cancelled",
};
export const STATUS_TEXT: Record<JobStatus | RunStatus, string> = {
  queued: "text-soft", resolving: "text-warn", downloading: "text-blue", processing: "text-warn", running: "text-blue",
  done: "text-good", failed: "text-bad", cancelled: "text-soft",
};
