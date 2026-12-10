import type { JobStatus, RunStatus } from "../domain/types";

const TONE: Record<JobStatus | RunStatus, string> = {
  queued: "bg-soft", resolving: "bg-warn", downloading: "bg-accent", processing: "bg-warn", running: "bg-accent",
  done: "bg-good", failed: "bg-bad", cancelled: "bg-edge",
};

export function ProgressBar({ value, status }: { value: number; status: JobStatus | RunStatus }) {
  const pct = status === "done" ? 100 : Math.max(0, Math.min(100, value));
  const busy = status === "resolving" || status === "processing" || status === "downloading" || status === "running";
  return (
    <div role="progressbar" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100} aria-label={status}
      className="h-1.5 overflow-hidden rounded-full bg-edge/50">
      <div className={`h-full rounded-full ${TONE[status]} w-full origin-left transition-transform duration-300 ease-linear`}
        style={{ transform: `scaleX(${(busy && pct < 3 ? 3 : pct) / 100})` }} />
    </div>
  );
}

export const STATUS_LABEL: Record<JobStatus | RunStatus, string> = {
  queued: "Waiting", resolving: "Looking for media", downloading: "Downloading", processing: "Finishing up",
  running: "Running", done: "Done", failed: "Failed", cancelled: "Cancelled",
};
export const STATUS_TEXT: Record<JobStatus | RunStatus, string> = {
  queued: "text-soft", resolving: "text-warn", downloading: "text-accent", processing: "text-warn", running: "text-accent",
  done: "text-good", failed: "text-bad", cancelled: "text-soft",
};
