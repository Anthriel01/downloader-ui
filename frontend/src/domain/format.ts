export function formatBytes(n: number | null | undefined): string {
  if (!n && n !== 0) return "";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0, v = n;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v >= 100 || i === 0 ? v.toFixed(0) : v.toFixed(1)} ${u[i]}`;
}
export const formatSpeed = (bps: number | null) => (bps ? `${formatBytes(bps)}/s` : "");
export function formatEta(s: number | null): string {
  if (s == null) return "";
  const m = Math.floor(s / 60), r = Math.round(s % 60);
  if (m >= 60) return `${Math.floor(m / 60)}h ${m % 60}m left`;
  return m ? `${m}m ${r}s left` : `${r}s left`;
}
export function formatDuration(s: number | null): string {
  if (s == null) return "";
  const m = Math.floor(s / 60), r = Math.round(s % 60);
  return `${m}:${String(r).padStart(2, "0")}`;
}
export function hostOf(url: string): string {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; }
}
// Accepts links pasted without http(s):// too; the server does the real parsing.
const URL_RE = /(?:https?:\/\/[^\s<>"')\]]+|\b(?:[a-z0-9-]+\.)+[a-z]{2,}\/[^\s<>"')\]]*)/gi;
export function extractUrls(text: string): string[] {
  const seen = new Set<string>();
  for (const m of text.matchAll(URL_RE)) seen.add(m[0].replace(/[.,;]+$/, ""));
  return [...seen];
}
