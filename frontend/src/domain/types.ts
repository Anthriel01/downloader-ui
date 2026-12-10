export type JobStatus =
  | "queued" | "resolving" | "downloading" | "processing" | "done" | "failed" | "cancelled";
export type ItemStatus = "pending" | "downloading" | "done" | "failed" | "skipped";
export type Quality = "best" | "1080p" | "720p" | "480p" | "audio";

export interface MediaItem {
  id: string;
  kind: "video" | "image" | "audio";
  index: number;
  title: string | null;
  thumbnail: string | null;
  filename: string | null;
  size_bytes: number | null;
  width: number | null;
  height: number | null;
  duration_s: number | null;
  status: ItemStatus;
  progress: number;
  error: string | null;
  download_url: string | null;
}

export interface Job {
  id: string;
  batch_id: string;
  url: string;
  platform: string | null;
  status: JobStatus;
  quality: string;
  title: string | null;
  uploader: string | null;
  thumbnail: string | null;
  progress: number;
  speed_bps: number | null;
  eta_s: number | null;
  items: MediaItem[];
  error: string | null;
  extractor: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface Settings {
  download_dir: string;
  concurrency: number;
  cookies_browser: "" | "chrome" | "edge" | "firefox" | "brave";
  cookies_file: string;
  filename_template: string;
  save_to_subfolders: boolean;
}

export interface CreateResult {
  batch_id: string;
  jobs: Job[];
  rejected: { line: string; reason: string }[];
}

export interface Health {
  ok: boolean;
  ytdlp: string;
  gallerydl: string | null;
  ffmpeg: boolean;
}

export const ACTIVE_STATUSES: JobStatus[] = ["queued", "resolving", "downloading", "processing"];
export const isActive = (j: Job) => ACTIVE_STATUSES.includes(j.status);
export const isFinished = (j: Job) => !isActive(j);

export interface ExtensionField {
  name: string; label: string; type: "text" | "url" | "number" | "textarea" | "select"; required: boolean;
  integer?: boolean; options?: string[] | null;
  default: string | number | null; help: string | null; min: number | null; max: number | null; placeholder: string | null;
}
export interface ExtensionManifest { id: string; name: string; description: string; fields: ExtensionField[] }
export type RunStatus = "queued" | "running" | "done" | "failed" | "cancelled";
export interface Run {
  id: string; ext_id: string; status: RunStatus; params: Record<string, unknown>; progress: number;
  message: string | null; log: string[]; artifacts: { index: number; name: string; size_bytes: number }[];
  result: Record<string, unknown> | null; error: string | null; created_at: string; finished_at: string | null;
}
export const isRunActive = (r: Run) => r.status === "queued" || r.status === "running";

export interface Probe {
  title: string | null; uploader: string | null; platform: string | null;
  duration_s: number | null; thumbnail: string | null;
}
