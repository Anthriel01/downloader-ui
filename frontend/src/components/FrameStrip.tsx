import { Check, Download, Film, Image as ImageIcon, Music, TriangleAlert } from "lucide-react";
import { formatBytes, formatDuration } from "../domain/format";
import type { MediaItem } from "../domain/types";

const KIND_ICON = { video: Film, image: ImageIcon, audio: Music };

/** One film frame per file, so a carousel reads as separate downloads. */
export function FrameStrip({ items }: { items: MediaItem[] }) {
  return (
    <div className="film rounded-lg">
      <ul className="flex gap-2 overflow-x-auto pb-0.5">
        {items.map((it) => <Frame key={it.id} item={it} />)}
      </ul>
    </div>
  );
}

function Frame({ item }: { item: MediaItem }) {
  const Icon = KIND_ICON[item.kind];
  const preview = item.thumbnail ?? (item.kind === "image" ? item.download_url : null);
  const meta = [formatDuration(item.duration_s), formatBytes(item.size_bytes)].filter(Boolean).join(", ");
  return (
    <li className="w-32 shrink-0" title={item.error ?? item.filename ?? item.title ?? ""}>
      <div className="relative grid aspect-[4/5] place-items-center overflow-hidden rounded bg-white/10 text-white/60">
        <Icon size={26} />
        {preview && (
          <img src={preview} alt="" loading="lazy" referrerPolicy="no-referrer"
            className="absolute inset-0 size-full object-cover"
            onError={(e) => { e.currentTarget.style.display = "none"; }} />
        )}
        <span className="absolute left-1 top-1 rounded bg-black/65 px-1.5 py-0.5 text-[0.65rem] font-semibold text-white">
          {item.index}
        </span>
        {item.status === "done" && item.download_url && (
          <>
            <span className="absolute right-1 top-1 grid size-5 place-items-center rounded-full bg-[#00795f] text-white">
              <Check size={12} strokeWidth={3} />
            </span>
            <a href={item.download_url} download aria-label={`Save file ${item.index}`}
              className="absolute inset-x-1 bottom-1 flex items-center justify-center gap-1 rounded bg-white/95 py-1.5 text-xs font-semibold text-[#131b33] hover:bg-white">
              <Download size={13} /> Save
            </a>
          </>
        )}
        {item.status === "failed" && (
          <span className="absolute inset-0 grid place-items-center bg-[#c62b39]/85 text-white"><TriangleAlert size={22} /></span>
        )}
        {item.status === "downloading" && (
          <span className="absolute inset-x-1 bottom-1 h-1.5 overflow-hidden rounded-full bg-black/50">
            <span className="block h-full bg-white transition-[width]" style={{ width: `${item.progress}%` }} />
          </span>
        )}
      </div>
      <p className="mt-1 truncate text-center text-[0.68rem] text-white/70">{meta || item.kind}</p>
    </li>
  );
}
