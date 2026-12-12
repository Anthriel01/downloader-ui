import { useEffect, useMemo, useRef, useState } from "react";
import { FileText, Scissors } from "lucide-react";
import { extractUrls } from "../domain/format";
import type { CreateResult, Quality } from "../domain/types";
import { useAction, useServices } from "../state/context";
import { useCutter } from "../state/cutter";
import { useQueueLinks } from "../state/useQueueLinks";

const QUALITIES: { value: Quality; label: string }[] = [
  { value: "best", label: "Best quality" }, { value: "1080p", label: "1080p" }, { value: "720p", label: "720p" },
  { value: "480p", label: "480p" }, { value: "audio", label: "Audio only" },
];

const append = (current: string, more: string) =>
  `${current}${current && !current.endsWith("\n") ? "\n" : ""}${more}`;

export function IntakePanel() {
  const { api, store, notify } = useServices();
  const act = useAction();
  const cut = useCutter();
  const [text, setText] = useState("");
  const [quality, setQuality] = useState<Quality>(() => (localStorage.getItem("quality") as Quality) || "best");
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const area = useRef<HTMLTextAreaElement>(null);
  const urls = useMemo(() => extractUrls(text), [text]);
  const queue = useQueueLinks();

  useEffect(() => { localStorage.setItem("quality", quality); }, [quality]);

  const report = (r: CreateResult) => {
    store.addJobs([...r.jobs, ...r.reused]);
    if (r.reused.length) notify(`${r.reused.length} already downloaded, not fetched again`, "info");
    const n = r.jobs.length;
    notify(`${n} ${n === 1 ? "link" : "links"} added to the queue`, n ? "good" : "info");
    if (r.rejected.length) notify(`Skipped ${r.rejected.length}: ${r.rejected[0].reason}`, "bad");
  };

  const run = (fn: () => Promise<void>) =>
    act(async () => { setBusy(true); try { await fn(); } finally { setBusy(false); } });
  const submit = () => {
    if (urls.length && !busy) void run(async () => { if (await queue(text, quality) !== "cancelled") setText(""); });
  };
  const upload = (file: File) => run(async () => report(await api.uploadList(file, quality)));
  const latestUpload = useRef(upload);
  latestUpload.current = upload;

  // Dropping a .txt anywhere queues every link in it; Ctrl+V outside a field fills the box.
  useEffect(() => {
    let depth = 0;
    const relevant = (e: DragEvent) =>
      !!e.dataTransfer?.types.some((t) => t === "Files" || t === "text/plain" || t === "text/uri-list");
    const enter = (e: DragEvent) => { if (relevant(e)) { e.preventDefault(); depth++; setDragging(true); } };
    const over = (e: DragEvent) => { if (relevant(e)) e.preventDefault(); };
    const leave = () => { if (--depth <= 0) { depth = 0; setDragging(false); } };
    const drop = (e: DragEvent) => {
      depth = 0;
      setDragging(false);
      if (!relevant(e)) return;
      e.preventDefault();
      const file = e.dataTransfer!.files[0];
      if (file) {
        if (!file.name.toLowerCase().endsWith(".txt")) return notify("Drop a .txt file with one link per line", "bad");
        void latestUpload.current(file);
      } else {
        const dropped = e.dataTransfer!.getData("text/uri-list") || e.dataTransfer!.getData("text/plain");
        setText((t) => append(t, dropped));
      }
    };
    const paste = (e: ClipboardEvent) => {
      if ((e.target as HTMLElement).closest?.("input, textarea")) return;
      const data = e.clipboardData?.getData("text/plain") ?? "";
      if (extractUrls(data).length) { setText((t) => append(t, data)); area.current?.focus(); }
    };
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    window.addEventListener("paste", paste);
    return () => {
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
      window.removeEventListener("paste", paste);
    };
  }, [notify]);

  return (
    <section aria-label="Add links"
      className={`rounded-2xl border p-2 focus-within:border-accent/60 ${dragging ? "border-dashed border-accent bg-accentwash" : "border-edge bg-sheet"}`}>
      <textarea
        ref={area} value={text} onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && urls.length) { e.preventDefault(); submit(); } }}
        rows={Math.min(6, Math.max(1, text.split("\n").length))} spellCheck={false} aria-label="Links"
        placeholder={dragging ? "Let go to add them" : "Paste a link, or drop a .txt list"}
        className="block w-full resize-none bg-transparent px-3 py-2.5 text-base outline-none placeholder:text-soft"
      />
      <div className="flex flex-wrap items-center gap-2">
        <button className="icon-btn" aria-label="Upload .txt list" title="Upload .txt list" disabled={busy} onClick={() => fileInput.current?.click()}>
          <FileText size={18} />
        </button>
        <select aria-label="Quality" value={quality} onChange={(e) => setQuality(e.target.value as Quality)}
          className="h-9 rounded-lg border border-edge bg-sheet px-2 text-sm text-soft">
          {QUALITIES.map((q) => <option key={q.value} value={q.value}>{q.label}</option>)}
        </select>
        {urls.length === 1 && (
          <button className="btn ml-auto" onClick={() => cut({ kind: "url", url: /^https?:/i.test(urls[0]) ? urls[0] : `https://${urls[0]}` })}>
            <Scissors size={15} /> Cut a part
          </button>
        )}
        <button className={`btn btn-primary !min-w-32 ${urls.length === 1 ? "" : "ml-auto"}`} disabled={!urls.length || busy} onClick={submit}>
          {busy ? "Adding…" : urls.length > 1 ? `Download ${urls.length}` : "Download"}
        </button>
      </div>
      <input ref={fileInput} type="file" accept=".txt,text/plain" hidden
        onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload(f); e.target.value = ""; }} />
    </section>
  );
}
