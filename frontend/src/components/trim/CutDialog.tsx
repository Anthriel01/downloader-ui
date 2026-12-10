import { useEffect, useRef, useState } from "react";
import { Play, X } from "lucide-react";
import { formatClock, parseClock } from "../../domain/time";
import type { Probe } from "../../domain/types";
import { useServices } from "../../state/context";
import { CLIP_EXTENSION, type CutSource } from "../../state/cutter";
import { MIN_CLIP, Timeline, type Range } from "./Timeline";

type Mode = "precise" | "fast";

export function CutDialog({ source, onClose }: { source: CutSource; onClose: () => void }) {
  const { api, store, notify } = useServices();
  const dialog = useRef<HTMLDialogElement>(null);
  const media = useRef<HTMLVideoElement>(null);
  const stopAt = useRef<number | null>(null);
  const [probe, setProbe] = useState<Probe | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [duration, setDuration] = useState<number | null>(source.kind === "item" ? source.duration : null);
  const [range, setRange] = useState<Range>({ start: 0, end: source.kind === "item" ? source.duration ?? 10 : 10 });
  const [playhead, setPlayhead] = useState<number | null>(null);
  const [mode, setMode] = useState<Mode>("precise");
  const [busy, setBusy] = useState(false);
  const [playable, setPlayable] = useState(source.kind === "item");
  const url = source.kind === "url" ? source.url : null;

  useEffect(() => { if (!dialog.current?.open) dialog.current?.showModal(); }, []);
  useEffect(() => {
    if (!url) return;
    let stale = false;
    api.probe(url).then(
      (p) => {
        if (stale) return;
        setProbe(p);
        if (p.duration_s) { setDuration(p.duration_s); setRange({ start: 0, end: p.duration_s }); }
      },
      (e: Error) => { if (!stale) setProblem(e.message); },
    );
    return () => { stale = true; };
  }, [api, url]);

  const close = () => dialog.current?.close();
  const seek = (t: number) => { stopAt.current = null; if (media.current) media.current.currentTime = t; };
  const preview = () => {
    const el = media.current;
    if (!el) return;
    el.currentTime = range.start;
    stopAt.current = range.end;
    void el.play();
  };
  const length = range.end - range.start;
  const valid = length >= MIN_CLIP / 2 && (duration === null || range.end <= duration + 0.05);
  const loading = url !== null && !probe && !problem;
  const title = source.kind === "item" ? source.title : probe?.title ?? source.url;

  const cut = async () => {
    setBusy(true);
    setProblem(null);
    const from = source.kind === "item" ? { job_id: source.jobId, item_id: source.itemId } : { url: source.url };
    try {
      store.addRun(await api.startRun(CLIP_EXTENSION, { ...from, start: range.start, end: range.end, mode }));
      notify("Cutting your clip", "good");
      location.hash = "";
      close();
    } catch (e) {
      setProblem(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };

  return (
    <dialog ref={dialog} onClose={onClose} aria-label="Cut a clip"
      className="modal m-auto max-h-[92vh] w-[min(40rem,calc(100%-1rem))] rounded-2xl border border-edge bg-sheet p-4 text-ink backdrop:bg-black/80"
      onKeyDown={(e) => {
        if ((e.target as HTMLElement).closest("input") || playhead === null) return;
        if (e.key === "i") setRange((r) => ({ start: Math.min(playhead, r.end - MIN_CLIP), end: r.end }));
        if (e.key === "o") setRange((r) => ({ start: r.start, end: Math.max(playhead, r.start + MIN_CLIP) }));
      }}>
      <div className="mb-3 flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <h2 className="text-xl font-bold">Cut a clip</h2>
          <p className="truncate text-sm text-soft" title={title}>{title}</p>
        </div>
        <button className="icon-btn" aria-label="Close" onClick={close}><X size={18} /></button>
      </div>

      {source.kind === "item" && (
        <video ref={media} src={source.src} controls={source.media === "audio"} playsInline preload="metadata"
          className={`mb-3 w-full rounded-lg bg-black ${source.media === "audio" ? "h-14" : "max-h-[42vh]"} ${playable ? "" : "hidden"}`}
          onClick={(e) => (e.currentTarget.paused ? void e.currentTarget.play() : e.currentTarget.pause())}
          onLoadedMetadata={(e) => {
            const d = e.currentTarget.duration;
            if (Number.isFinite(d)) { setDuration(d); setRange({ start: 0, end: d }); }
          }}
          onTimeUpdate={(e) => {
            const el = e.currentTarget;
            setPlayhead(el.currentTime);
            if (stopAt.current !== null && el.currentTime >= stopAt.current) { el.pause(); stopAt.current = null; }
          }}
          onError={() => setPlayable(false)} />
      )}
      {source.kind === "item" && !playable && <p className="mb-3 text-sm text-warn">This format can't be previewed here. You can still cut it by time.</p>}
      {url && (
        <div className="mb-3 grid aspect-video max-h-[34vh] w-full place-items-center overflow-hidden rounded-lg bg-black text-sm text-soft">
          {loading ? "Reading the link…" : probe?.thumbnail
            ? <img src={probe.thumbnail} alt="" referrerPolicy="no-referrer" className="size-full object-contain" onError={(e) => { e.currentTarget.style.display = "none"; }} />
            : "No preview for this link"}
        </div>
      )}

      {duration ? (
        <Timeline duration={duration} range={range} playhead={playhead} onScrub={source.kind === "item" ? seek : undefined}
          onChange={(next, moved) => { setRange(next); seek(next[moved]); }} />
      ) : (
        !loading && <p className="text-sm text-soft">The length is unknown, so type the start and end times.</p>
      )}

      <div className="mt-3 flex flex-wrap items-end gap-3">
        <TimeField label="Start" value={range.start} onCommit={(t) => { setRange((r) => ({ ...r, start: t })); seek(t); }}
          fromPlayhead={playable && playhead !== null ? playhead : null} />
        <TimeField label="End" value={range.end} onCommit={(t) => { setRange((r) => ({ ...r, end: t })); seek(t); }}
          fromPlayhead={playable && playhead !== null ? playhead : null} />
        <p className="ml-auto pb-2 text-sm text-soft">{valid ? `${formatClock(length)} long` : <span className="text-bad">End must be after start</span>}</p>
      </div>

      {problem && <p role="alert" className="mt-3 text-sm text-bad [overflow-wrap:anywhere]">{problem}</p>}

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <select aria-label="Cut accuracy" value={mode} onChange={(e) => setMode(e.target.value as Mode)}
          className="h-10 rounded-lg border border-edge bg-sheet px-2 text-sm text-soft">
          <option value="precise">Exact cut</option>
          <option value="fast">Fast cut, may shift a few seconds</option>
        </select>
        {playable && <button className="btn" onClick={preview}><Play size={15} /> Play selection</button>}
        <button className="btn btn-primary ml-auto !min-w-28" disabled={!valid || busy || loading} onClick={() => void cut()}>
          {busy ? "Starting…" : "Cut"}
        </button>
      </div>
    </dialog>
  );
}

function TimeField({ label, value, onCommit, fromPlayhead }: { label: string; value: number; onCommit: (t: number) => void; fromPlayhead: number | null }) {
  const [draft, setDraft] = useState<string | null>(null);
  const commit = () => {
    const t = draft === null ? null : parseClock(draft);
    if (t !== null) onCommit(t);
    setDraft(null);
  };
  return (
    <div>
      <label className="block text-xs font-medium text-soft">{label}
        <input className="field mt-1 block !w-24 font-mono tabular-nums" inputMode="decimal" value={draft ?? formatClock(value)}
          onChange={(e) => setDraft(e.target.value)} onBlur={commit}
          onKeyDown={(e) => { if (e.key === "Enter") commit(); }} />
      </label>
      {fromPlayhead !== null && (
        <button className="mt-1 rounded text-xs text-accent" onClick={() => onCommit(Math.round(fromPlayhead * 10) / 10)}>Use current frame</button>
      )}
    </div>
  );
}
