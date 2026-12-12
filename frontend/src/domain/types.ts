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
  /** A phone saved this file; the PC copy may be gone. */
  delivered: boolean;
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
  /** Downloaded with the data saver (capped quality, smallest formats). */
  data_saver: boolean;
}

export type DataSaverMode = "auto" | "on" | "off";
export type SaverQuality = "1080p" | "720p" | "480p" | "audio";

export interface Settings {
  download_dir: string;
  concurrency: number;
  cookies_browser: "" | "chrome" | "edge" | "firefox" | "brave";
  cookies_file: string;
  filename_template: string;
  save_to_subfolders: boolean;
  data_saver: DataSaverMode;
  saver_quality: SaverQuality;
  /** Ask before a transfer bigger than this while the saver is on; 0 = never ask. */
  confirm_above_mb: number;
  /** Keep the PC copy after the phone saved a file. */
  keep_after_delivery: boolean;
}

export interface CreateResult {
  batch_id: string;
  jobs: Job[];
  rejected: { line: string; reason: string }[];
  /** Already downloaded in this quality: reused instead of fetched again (data saver). */
  reused: Job[];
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
  /** Approximate bytes per quality ("best", "720p", "audio", ...); missing when unknown. */
  size_estimates: Partial<Record<Quality, number>>;
}

export type LinkCost = "free" | "metered" | "unknown";
export type PeerPath = "direct" | "relay" | "local" | "unknown";
export interface DataPolicy {
  saver: boolean; reason: string; quality_cap: SaverQuality | null; smallest_formats: boolean;
  previews: boolean; confirm_above_bytes: number | null;
}
export interface NetworkInfo { pc: LinkCost; client: LinkCost; path: PeerPath; relay: string | null; policy: DataPolicy }
export interface RemoteInfo {
  enabled: boolean; vpn: "missing" | "up" | "down"; addresses: string[]; dns_name: string | null; port: number; code: string;
}
