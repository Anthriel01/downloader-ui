import type { ReactNode } from "react";

export interface ResultView { node: ReactNode; urls?: string[] }
type Result = Record<string, unknown>;

/** How each extension's result is shown. A new extension adds an entry; nothing else changes. */
export const resultViews: Record<string, (r: Result) => ResultView> = {
  "popular-videos": (r) => {
    const videos = (r.videos ?? []) as { index: number; url: string; title: string; views_text: string }[];
    return {
      urls: videos.map((v) => v.url),
      node: (
        <div className="mt-3">
          <p className="mb-1 text-sm"><b>{String(r.channel_title ?? "")}</b>, {videos.length} videos</p>
          <ol className="max-h-60 divide-y divide-edge/60 overflow-auto text-sm">
            {videos.map((v) => (
              <li key={v.index} className="flex gap-3 py-1.5">
                <span className="w-8 shrink-0 text-right text-soft">{v.index}</span>
                <a href={v.url} target="_blank" rel="noreferrer" className="min-w-0 flex-1 truncate hover:text-accent">{v.title || v.url}</a>
                <span className="shrink-0 text-soft">{v.views_text}</span>
              </li>
            ))}
          </ol>
        </div>
      ),
    };
  },
  "speech-dataset": (r) => {
    const videos = (r.videos ?? []) as { url: string; title: string | null; clip_count: number; transcript_type: string; status: string }[];
    return {
      node: (
        <div className="mt-3 text-sm">
          <p><b>{Number(r.total_clips ?? 0)}</b> audio clips from {videos.length} videos</p>
          <p className="break-all font-mono text-xs text-soft">{String(r.output_dir ?? "")}</p>
          <ul className="mt-1 max-h-48 divide-y divide-edge/60 overflow-auto">
            {videos.map((v, i) => (
              <li key={i} className="flex gap-3 py-1.5">
                <span className="min-w-0 flex-1 truncate">{v.title || v.url}</span>
                <span className="shrink-0 text-soft">{v.clip_count ? `${v.clip_count} clips, ${v.transcript_type} subtitles` : v.status}</span>
              </li>
            ))}
          </ul>
        </div>
      ),
    };
  },
};
