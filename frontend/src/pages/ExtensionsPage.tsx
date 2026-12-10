import { useEffect, useState, type FormEvent } from "react";
import { AudioLines, Play, Puzzle, TrendingUp, Upload } from "lucide-react";
import { RunCard } from "../components/RunCard";
import type { ExtensionField, ExtensionManifest } from "../domain/types";
import { useAction, useLive, useServices } from "../state/context";
import { CLIP_EXTENSION } from "../state/cutter";

const ICONS: Record<string, typeof Puzzle> = { "popular-videos": TrendingUp, "speech-dataset": AudioLines };

export function ExtensionsPage({ onQueue }: { onQueue: (urls: string[]) => void }) {
  const { api } = useServices();
  const act = useAction();
  const [list, setList] = useState<ExtensionManifest[] | null>(null);
  const [selected, setSelected] = useState("");
  const { runs } = useLive();

  useEffect(() => {
    void act(async () => {
      const l = (await api.listExtensions()).filter((e) => e.id !== CLIP_EXTENSION); // has its own dialog
      setList(l);
      setSelected((s) => s || (l[0]?.id ?? ""));
    });
  }, [api, act]);

  const ext = list?.find((e) => e.id === selected);
  const own = runs.filter((r) => r.ext_id === selected);

  return (
    <div className="grid items-start gap-4 md:grid-cols-[17rem_1fr]">
      <nav aria-label="Extensions" className="flex flex-col gap-2">
        <h1 className="mb-1 text-3xl font-bold">Extensions</h1>
        {list === null && <p className="text-soft">Loading extensions…</p>}
        {list?.map((e) => {
          const Icon = ICONS[e.id] ?? Puzzle;
          const on = e.id === selected;
          return (
            <button key={e.id} onClick={() => setSelected(e.id)} aria-current={on ? "page" : undefined}
              className={`flex gap-3 rounded-xl border-2 p-3 text-left ${on ? "border-accent bg-sheet" : "border-transparent bg-sheet/60 hover:bg-sheet"}`}>
              <span className={`grid size-9 shrink-0 place-items-center rounded-lg ${on ? "bg-accent text-sheet" : "bg-accentwash text-accent"}`}>
                <Icon size={18} />
              </span>
              <span>
                <span className="block text-sm font-semibold">{e.name}</span>
                <span className="block text-xs text-soft">{e.description}</span>
              </span>
            </button>
          );
        })}
      </nav>
      {ext && (
        <div className="min-w-0 space-y-3">
          <ExtensionForm key={ext.id} ext={ext} />
          {own.map((r) => <RunCard key={r.id} run={r} onQueue={onQueue} />)}
          {own.length === 0 && <p className="py-6 text-center text-soft">Results appear here after you run it.</p>}
        </div>
      )}
    </div>
  );
}

/** Built from the manifest, so new extensions need no new form code. */
function ExtensionForm({ ext }: { ext: ExtensionManifest }) {
  const { api, store } = useServices();
  const act = useAction();
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(ext.fields.map((f) => [f.name, f.default == null ? "" : String(f.default)])),
  );
  const [busy, setBusy] = useState(false);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const params = Object.fromEntries(
      ext.fields
        .filter((f) => values[f.name].trim() !== "")
        .map((f) => [f.name, f.type === "number" ? Number(values[f.name]) : values[f.name]]),
    );
    void act(async () => {
      setBusy(true);
      try { store.addRun(await api.startRun(ext.id, params)); } finally { setBusy(false); }
    });
  };

  return (
    <form onSubmit={submit} className="space-y-3 rounded-2xl border border-edge bg-sheet p-4 sm:p-5">
      <h2 className="text-2xl font-bold">{ext.name}</h2>
      {ext.fields.map((f) => (
        <Field key={f.name} field={f} value={values[f.name]} onChange={(v) => setValues((s) => ({ ...s, [f.name]: v }))} />
      ))}
      <button className="btn btn-primary !min-h-11 !px-5" disabled={busy}><Play size={16} /> Run</button>
    </form>
  );
}

function Field({ field: f, value, onChange }: { field: ExtensionField; value: string; onChange: (v: string) => void }) {
  const common = { id: f.name, required: f.required, value, placeholder: f.placeholder ?? undefined };
  return (
    <div>
      <div className="mb-1 flex items-end justify-between">
        <label htmlFor={f.name} className="text-sm font-semibold">{f.label}</label>
        {f.type === "textarea" && (
          <label className="inline-flex cursor-pointer items-center gap-1 rounded text-xs font-medium text-accent focus-within:ring-2 focus-within:ring-accent">
            <Upload size={13} /> Load from .txt
            <input type="file" accept=".txt,text/plain" className="sr-only"
              onChange={async (e) => { const file = e.target.files?.[0]; e.target.value = ""; if (file) onChange(await file.text()); }} />
          </label>
        )}
      </div>
      {f.type === "select" ? (
        <select {...common} className="field" onChange={(e) => onChange(e.target.value)}>
          {f.options?.map((o) => <option key={o} value={o}>{o}</option>)}
        </select>
      ) : f.type === "textarea" ? (
        <textarea {...common} rows={6} spellCheck={false} className="field font-mono !text-[0.85rem]" onChange={(e) => onChange(e.target.value)} />
      ) : (
        <input {...common} className="field" type={f.type === "number" ? "number" : "text"}
          min={f.min ?? undefined} max={f.max ?? undefined} onChange={(e) => onChange(e.target.value)} />
      )}
      {f.help && <p className="mt-1 text-xs text-soft">{f.help}</p>}
    </div>
  );
}
