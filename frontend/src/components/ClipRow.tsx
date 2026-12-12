import { CircleStop, Download, FolderOpen, Scissors, Trash2 } from "lucide-react";
import { formatBytes } from "../domain/format";
import { formatClock } from "../domain/time";
import { isRunActive, type Run } from "../domain/types";
import { useAction, useServices } from "../state/context";
import { ProgressBar, STATUS_TEXT } from "./ProgressBar";
import { SaveButton } from "./SaveButton";

export function ClipRow({ run }: { run: Run }) {
  const { api, store, device } = useServices();
  const act = useAction();
  const active = isRunActive(run);
  const result = (run.result ?? {}) as { title?: string; filename?: string; size_bytes?: number };
  const range = `${formatClock(Number(run.params.start))} to ${formatClock(Number(run.params.end))}`;
  const file = run.artifacts[0];
  const remove = () => act(async () => { await api.removeRun(run.id); store.dropRun(run.id); });

  return (
    <li className="flex items-center gap-3 py-2">
      <span className="grid size-11 shrink-0 place-items-center rounded-lg bg-raise text-soft"><Scissors size={17} /></span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium" title={result.filename}>{result.filename ?? result.title ?? String(run.params.url ?? "New clip")}</span>
        <span className="block truncate text-xs text-soft" title={run.error ?? undefined}>
          {active && <span className={STATUS_TEXT[run.status]}>Cutting {Math.floor(run.progress)}%, </span>}
          {run.status === "failed" && <span className="text-bad">{run.error ?? "Failed"}, </span>}
          {run.status === "cancelled" && "Cancelled, "}
          {range}{result.size_bytes ? `, ${formatBytes(result.size_bytes)}` : ""}
        </span>
        {active && <span className="mt-1.5 block"><ProgressBar value={run.progress} status={run.status} /></span>}
      </span>
      {active ? (
        <button className="icon-btn" aria-label="Stop" title="Stop" onClick={() => void act(() => api.cancelRun(run.id))}><CircleStop size={17} /></button>
      ) : (
        <>
          {file && <SaveButton className="icon-btn" path={`/api/runs/${run.id}/artifacts/${file.index}`} filename={file.name}
            label="Save clip" size={file.size_bytes}><Download size={17} /></SaveButton>}
          {file && device.kind === "web" && <button className="icon-btn" aria-label="Open folder" title="Open folder" onClick={() => void act(() => api.openRunFolder(run.id))}><FolderOpen size={16} /></button>}
          <button className="icon-btn" aria-label="Remove from list" title="Remove from list" onClick={() => void remove()}><Trash2 size={16} /></button>
        </>
      )}
    </li>
  );
}
