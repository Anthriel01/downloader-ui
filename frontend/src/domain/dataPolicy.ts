import type { DataPolicy, Quality } from "./types";

const HEIGHT: Partial<Record<Quality, number>> = { "1080p": 1080, "720p": 720, "480p": 480 };

/** Same rule as the backend's DataPolicy.cap: never above the cap, audio stays audio. */
export function capQuality(requested: Quality, policy: DataPolicy | null | undefined): Quality {
  const cap = policy?.saver ? policy.quality_cap : null;
  if (!cap || requested === "audio") return requested;
  if (cap === "audio") return "audio";
  const want = HEIGHT[requested];
  return want === undefined || want > (HEIGHT[cap] ?? 0) ? cap : requested;
}

/** Bytes over the "ask first" threshold, or null when no question is needed. */
export function needsConfirm(bytes: number | null | undefined, policy: DataPolicy | null | undefined): number | null {
  const limit = policy?.saver ? policy.confirm_above_bytes : null;
  return limit && bytes && bytes > limit ? bytes : null;
}
