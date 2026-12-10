import { useEffect, useMemo, useRef, useState } from "react";
import { ClipboardPaste, Download, FileText, X } from "lucide-react";
import { extractUrls, hostOf } from "../domain/format";
import type { CreateResult, Quality } from "../domain/types";
import { useAction, useServices } from "../state/context";

const QUALITIES: { value: Quality; label: string }[] = [
  { value: "best", label: "Best" }, { value: "1080p", label: "1080p" }, { value: "720p", label: "720p" },
  { value: "480p", label: "480p" }, { value: "audio", label: "Audio only" },
];

const append = (current: string, more: string) =>
  `${current}${current && !current.endsWith("\n") ? "\n" : ""}${more}`;

export function IntakePanel() {
  const { api, store, notify } = useServices();
  const act = useAction();
  const [text, setText] = useState("");
  const [quality, setQuality] = useState<Quality>(() => (localStorage.getItem("quality") as Quality) || "best");
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const area = useRef<HTMLTextAreaElement>(null);
  const urls = useMemo(() => extractUrls(text), [text]);

  useEffect(() => { localStorage.setItem("quality", quality); }, [quality]);

  const report = (r: CreateResult) => {
    store.addJobs(r.jobs);
    const n = r.jobs.length;
    notify(`${n} ${n === 1 ? "link" : "links"} added to the queue`, n ? "good" : "info");
    if (r.rejected.length) notify(`Skipped ${r.rejected.length}: ${r.rejected[0].reason}`, "bad");
  };

  const run = (fn: () => Promise<void>) =>
    act(async () => { setBusy(true); try { await fn(); } finally { setBusy(false); } });
  const submit = () => {
    if (urls.length && !busy) void run(async () => { report(await api.createJobs([text], quality)); setText(""); });
  };
  const upload = (file: File) => run(async () => report(await api.uploadList(file, quality)));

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
        void upload(file);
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
  });

  const fromClipboard = () => act(async () => {
    const data = await navigator.clipboard.readText();
    if (!extractUrls(data).length) return notify("No link found on the clipboard", "bad");
    setText((t) => append(t, data));
  });

  return (
    <section aria-label="Add links"
      className={`rounded-2xl border-2 p-4 transition-colors sm:p-6 ${dragging ? "border-dashed border-blue bg-bluewash" : "border-blue bg-sheet"}`}>
      <h1 className="text-3xl font-bold sm:text-[2.5rem] sm:leading-[1.05]">
        {dragging ? "Let go to add them" : "Drop in a link, get every file behind it"}
      </h1>
      <p className="mt-2 max-w-[62ch] text-soft">
        Videos, photos and each slide of a carousel come down separately. Paste as many links as you like, or drop a .txt list anywhere.
      </p>
      <textarea
        ref={area} value={text} onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); submit(); } }}
        rows={Math.min(8, Math.max(3, text.split("\n").length))} spellCheck={false} aria-label="Links"
        placeholder={"https://www.instagram.com/p/...\nhttps://www.tiktok.com/@user/video/..."}
        className="field mt-4 resize-y font-mono !text-[0.85rem] leading-relaxed"
      />
      {urls.length > 0 && (
        <ul className="mt-3 flex max-h-24 flex-wrap gap-1.5 overflow-auto" aria-label="Detected links">
          {urls.map((u, i) => (
            <li key={u} title={u} className="inline-flex items-center gap-1.5 rounded-full bg-bluewash py-1 pl-1 pr-3 text-xs font-medium">
              <span className="grid size-5 place-items-center rounded-full bg-blue text-[0.65rem] font-semibold text-sheet">{i + 1}</span>
              {hostOf(u)}
            </li>
          ))}
        </ul>
      )}
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <button className="btn btn-primary !min-h-11 !px-5" disabled={!urls.length || busy} onClick={submit}>
          <Download size={18} /> {urls.length > 1 ? `Download ${urls.length} links` : "Download"}
        </button>
        <button className="btn !min-h-11" disabled={busy} onClick={() => fileInput.current?.click()}>
          <FileText size={17} /> Upload .txt list
        </button>
        <button className="btn !min-h-11" onClick={() => void fromClipboard()}><ClipboardPaste size={17} /> Paste</button>
        {text && <button className="icon-btn" aria-label="Clear the box" onClick={() => setText("")}><X size={18} /></button>}
        <div role="radiogroup" aria-label="Quality" className="flex flex-wrap rounded-lg border border-edge p-0.5 sm:ml-auto">
          {QUALITIES.map((q) => (
            <button key={q.value} role="radio" aria-checked={quality === q.value} onClick={() => setQuality(q.value)}
              className={`rounded-md px-2.5 py-1.5 text-xs font-medium ${quality === q.value ? "bg-ink text-sheet" : "text-soft hover:text-ink"}`}>
              {q.label}
            </button>
          ))}
        </div>
      </div>
      <input ref={fileInput} type="file" accept=".txt,text/plain" hidden
        onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload(f); e.target.value = ""; }} />
    </section>
  );
}
