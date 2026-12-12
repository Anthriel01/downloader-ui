import { useState } from "react";
import { Download, Film, Image as ImageIcon, Music, Scissors, TriangleAlert } from "lucide-react";
import { formatBytes, formatDuration } from "../domain/format";
import type { Job, MediaItem } from "../domain/types";
import { useCutter } from "../state/cutter";
import { usePreviews, useServices } from "../state/context";
import { SaveButton } from "./SaveButton";

const KIND_ICON = { video: Film, image: ImageIcon, audio: Music };
const PAGE = 21;

export function Preview({ item, className }: { item: MediaItem; className: string }) {
  const { api } = useServices();
  const previews = usePreviews(); // data saver: no thumbnails
  const Icon = KIND_ICON[item.kind];
  const raw = item.thumbnail ?? (item.kind === "image" ? item.download_url : null);
  const src = previews && raw ? api.url(raw) : null;
  return (
    <span className={`relative grid shrink-0 place-items-center overflow-hidden bg-raise text-soft ${className}`}>
      <Icon size={18} />
      {src && (
        <img src={src} alt="" loading="lazy" referrerPolicy="no-referrer" className="absolute inset-0 size-full object-cover"
          onError={(e) => { e.currentTarget.style.display = "none"; }} />
      )}
    </span>
  );
}

/** One tile per file, so a carousel reads as separate downloads. */
export function FrameGrid({ items, job }: { items: MediaItem[]; job: Job }) {
  const [limit, setLimit] = useState(PAGE);
  return (
    <>
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(5.5rem,1fr))] gap-2">
        {items.slice(0, limit).map((it) => <Frame key={it.id} item={it} job={job} />)}
      </ul>
      {items.length > limit && (
        <button className="btn mt-2" onClick={() => setLimit(limit + PAGE)}>Show {Math.min(PAGE, items.length - limit)} more</button>
      )}
    </>
  );
}

function Frame({ item, job }: { item: MediaItem; job: Job }) {
  const cut = useCutter();
  const { api } = useServices();
  const jobId = job.id;
  const meta = [formatDuration(item.duration_s), formatBytes(item.size_bytes)].filter(Boolean).join(", ");
  const saveable = item.status === "done" && item.download_url;
  const tile = (
    <>
      <Preview item={item} className="aspect-square w-full rounded-lg" />
      <span className="absolute left-1 top-1 rounded bg-black/75 px-1.5 text-xs font-semibold">{item.index}</span>
      {saveable && <span className="absolute right-1 top-1 grid size-6 place-items-center rounded-md bg-black/75 [@media(hover:hover)]:opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100"><Download size={13} /></span>}
      {item.status === "failed" && (
        <span className="absolute inset-0 grid place-items-center rounded-lg bg-black/70 text-bad"><TriangleAlert size={20} /></span>
      )}
      {item.status === "downloading" && (
        <span className="absolute inset-x-1 bottom-1 h-1 overflow-hidden rounded-full bg-black/70">
          <span className="block h-full bg-accent transition-[width]" style={{ width: `${item.progress}%` }} />
        </span>
      )}
    </>
  );
  return (
    <li title={item.error ?? item.filename ?? item.title ?? ""}>
      {saveable ? (
        <SaveButton path={item.download_url!} filename={item.filename ?? `file ${item.index}`} label={`Save file ${item.index}`}
          item={{ job, item }} size={item.size_bytes}
          className="group relative block w-full rounded-lg transition-transform duration-150 ease-out active:scale-[0.97]">{tile}</SaveButton>
      ) : (
        <div className="relative">{tile}</div>
      )}
      <p className="mt-1 truncate text-center text-xs text-soft">{meta || item.kind}</p>
      {saveable && item.kind !== "image" && (
        <button className="btn mt-1 !min-h-8 w-full !gap-1 !px-1 !text-xs" onClick={() => cut({
          kind: "item", jobId, itemId: item.id, src: api.url(item.download_url!), title: item.title ?? item.filename ?? "Clip",
          duration: item.duration_s, media: item.kind === "audio" ? "audio" : "video",
        })}><Scissors size={12} /> Cut</button>
      )}
    </li>
  );
}
