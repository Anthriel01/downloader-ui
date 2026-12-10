import { useRef, type KeyboardEvent, type PointerEvent } from "react";
import { formatClock } from "../../domain/time";

export interface Range { start: number; end: number }
export const MIN_CLIP = 0.1;

interface Props {
  duration: number;
  range: Range;
  playhead: number | null;
  onChange(next: Range, moved: "start" | "end"): void;
  onScrub?(time: number): void;
}

/** Two draggable handles over the whole length. While the pointer is down the handle is the finger: no easing. */
export function Timeline({ duration, range, playhead, onChange, onScrub }: Props) {
  const track = useRef<HTMLDivElement>(null);
  const dragging = useRef<"start" | "end" | "scrub" | null>(null);

  const timeAt = (x: number) => {
    const box = track.current!.getBoundingClientRect();
    return Math.min(duration, Math.max(0, ((x - box.left) / box.width) * duration));
  };
  const move = (edge: "start" | "end", t: number) => {
    const value = Math.round(t * 10) / 10;
    onChange(
      edge === "start"
        ? { start: Math.max(0, Math.min(value, range.end - MIN_CLIP)), end: range.end }
        : { start: range.start, end: Math.min(duration, Math.max(value, range.start + MIN_CLIP)) },
      edge,
    );
  };
  const down = (what: "start" | "end" | "scrub") => (e: PointerEvent) => {
    if (dragging.current) return; // ignore a second finger
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    dragging.current = what;
    if (what === "scrub") onScrub?.(timeAt(e.clientX));
  };
  const drag = (e: PointerEvent) => {
    const what = dragging.current;
    if (!what) return;
    if (what === "scrub") onScrub?.(timeAt(e.clientX));
    else move(what, timeAt(e.clientX));
  };
  const up = () => { dragging.current = null; };
  const key = (edge: "start" | "end") => (e: KeyboardEvent) => {
    const step = e.shiftKey ? 1 : 0.1;
    const dir = e.key === "ArrowLeft" || e.key === "ArrowDown" ? -1 : e.key === "ArrowRight" || e.key === "ArrowUp" ? 1 : 0;
    if (!dir) return;
    e.preventDefault();
    move(edge, range[edge] + dir * step);
  };
  const pct = (t: number) => `${(t / duration) * 100}%`;
  const events = { onPointerMove: drag, onPointerUp: up, onPointerCancel: up };

  return (
    <div className="touch-none select-none px-6">
      <div ref={track} className="relative h-12 cursor-pointer rounded-md bg-raise" onPointerDown={down("scrub")} {...events}>
        <div className="absolute inset-y-0 border-y-2 border-accent bg-accentwash" style={{ left: pct(range.start), width: pct(range.end - range.start) }} />
        {playhead !== null && <div className="pointer-events-none absolute inset-y-1 w-px bg-ink" style={{ left: pct(playhead) }} />}
        {(["start", "end"] as const).map((edge) => (
          <div key={edge} role="slider" tabIndex={0} aria-label={edge === "start" ? "Clip start" : "Clip end"}
            aria-valuemin={0} aria-valuemax={duration} aria-valuenow={range[edge]} aria-valuetext={formatClock(range[edge])}
            onPointerDown={down(edge)} onKeyDown={key(edge)} {...events}
            className={`absolute inset-y-0 z-10 grid w-6 cursor-ew-resize place-items-center bg-accent before:absolute before:inset-y-0 before:-inset-x-2.5 before:content-[''] ${edge === "start" ? "-translate-x-full rounded-l-md" : "rounded-r-md"}`}
            style={{ left: pct(range[edge]) }}>
            <span className="h-5 w-0.5 rounded bg-black/60" />
          </div>
        ))}
      </div>
    </div>
  );
}
