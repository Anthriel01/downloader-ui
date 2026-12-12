import { CircleStop, Download, FolderOpen, ListPlus, Trash2 } from "lucide-react";
import { formatBytes } from "../domain/format";
import { isRunActive, type Run } from "../domain/types";
import { useAction, useServices } from "../state/context";
import { ProgressBar, STATUS_LABEL, STATUS_TEXT } from "./ProgressBar";
import { resultViews } from "./resultViews";
import { SaveButton } from "./SaveButton";

export function RunCard({ run, onQueue }: { run: Run; onQueue: (urls: string[]) => void }) {
  const { api, store, device } = useServices();
  const act = useAction();
  const active = isRunActive(run);
  const view = run.result ? resultViews[run.ext_id]?.(run.result) : undefined;
  const remove = () => act(async () => { await api.removeRun(run.id); store.dropRun(run.id); });

  return (
    <article className="rounded-xl border border-edge bg-sheet p-3 sm:p-4">
      <header className="flex flex-wrap items-center gap-2">
        <p className={`flex-1 text-sm font-semibold ${STATUS_TEXT[run.status]}`}>
          {STATUS_LABEL[run.status]}
          <span className="ml-2 font-normal text-soft">{new Date(run.created_at).toLocaleString()}</span>
        </p>
        {!!view?.urls?.length && (
          <button className="btn btn-primary" onClick={() => onQueue(view.urls!)}>
            <ListPlus size={16} /> Download these {view.urls.length}
          </button>
        )}
        {run.status === "done" && device.kind === "web" && (
          <button className="icon-btn" aria-label="Open folder" title="Open folder" onClick={() => void act(() => api.openRunFolder(run.id))}>
            <FolderOpen size={17} />
          </button>
        )}
        {active ? (
          <button className="icon-btn" aria-label="Stop" title="Stop" onClick={() => void act(() => api.cancelRun(run.id))}>
            <CircleStop size={17} />
          </button>
        ) : (
          <button className="icon-btn" aria-label="Remove run" title="Remove run" onClick={() => void remove()}>
            <Trash2 size={17} />
          </button>
        )}
      </header>
      <div className="mt-2"><ProgressBar value={run.progress} status={run.status} /></div>
      {active && run.message && <p className="mt-1.5 text-xs text-soft">{run.message}</p>}
      {run.error && <p className="mt-2 rounded-lg border border-bad/40 px-3 py-2 text-sm text-bad [overflow-wrap:anywhere]">{run.error}</p>}
      {view?.node}
      {run.artifacts.length > 0 && (
        <ul className="mt-3 flex flex-wrap gap-2">
          {run.artifacts.map((a) => (
            <li key={a.index} className="min-w-0 max-w-full">
              <SaveButton className="btn max-w-full" label={`Save ${a.name}`} path={`/api/runs/${run.id}/artifacts/${a.index}`}
                filename={a.name} size={a.size_bytes}>
                <Download size={15} className="shrink-0" /> <span className="truncate">{a.name}</span>
                <span className="shrink-0 font-normal text-soft">{formatBytes(a.size_bytes)}</span>
              </SaveButton>
            </li>
          ))}
        </ul>
      )}
      {run.log.length > 0 && (
        <details className="mt-3 text-xs">
          <summary className="cursor-pointer font-medium text-soft">Log</summary>
          <pre className="mt-2 max-h-48 overflow-auto rounded-lg bg-black p-3 font-mono text-white/85">{run.log.join("\n")}</pre>
        </details>
      )}
    </article>
  );
}
