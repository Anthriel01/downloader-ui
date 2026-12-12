import { useState, type ReactNode } from "react";
import { Search } from "lucide-react";
import logo from "../../../assets/logo.jpg";
import { IntakePanel } from "../components/IntakePanel";
import { ClipRow } from "../components/ClipRow";
import { JobRow } from "../components/JobRow";
import { SaveButton } from "../components/SaveButton";
import { CLIP_EXTENSION } from "../state/cutter";
import { isActive, type Job } from "../domain/types";
import { useAction, useLive, useServices } from "../state/context";

const PREVIEW = 5;
const broken = (j: Job) => j.status === "failed" || j.status === "cancelled";

export function DownloadsPage() {
  const { api, store } = useServices();
  const { jobs, runs } = useLive();
  const clips = runs.filter((r) => r.ext_id === CLIP_EXTENSION);
  const act = useAction();
  const [query, setQuery] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [showFailed, setShowFailed] = useState(false);
  const [showAllFailed, setShowAllFailed] = useState(false);
  const [showQueued, setShowQueued] = useState(false);
  const [retrying, setRetrying] = useState(false);

  const q = query.trim().toLowerCase();
  const found = q ? jobs.filter((j) => `${j.title ?? ""} ${j.url} ${j.uploader ?? ""}`.toLowerCase().includes(q)) : jobs;
  const running = found.filter((j) => isActive(j) && j.status !== "queued");
  const queued = found.filter((j) => j.status === "queued");
  const failed = found.filter(broken);
  const done = found.filter((j) => j.status === "done");
  const ready = done.filter((j) => j.items.some((i) => i.status === "done"));

  // Overall progress covers only batches that still have work, not the whole history.
  const batches = new Set(jobs.filter(isActive).map((j) => j.batch_id));
  const current = jobs.filter((j) => batches.has(j.batch_id));
  const finished = current.filter((j) => !isActive(j)).length;

  const rows = (list: Job[]) => (
    <ul className="divide-y divide-edge/70">
      {list.map((j) => (
        <JobRow key={j.id} job={j} open={openId === j.id} onToggle={() => setOpenId(openId === j.id ? null : j.id)} />
      ))}
    </ul>
  );
  // Each section clears only its own rows; downloaded files stay on disk.
  const clear = (list: Job[]) => act(async () => {
    const ids = new Set(list.map((j) => j.id));
    for (const id of ids) await api.remove(id);
    store.dropJobs((j) => ids.has(j.id));
  });
  const retryable = failed.filter((j) => j.status === "failed");
  const retryAll = () => act(async () => {
    setRetrying(true);
    try { for (const j of retryable) await api.retry(j.id); } finally { setRetrying(false); }
  });

  return (
    <div className="space-y-6">
      {jobs.length > 0 && <h1 className="sr-only">Downloads</h1>}
      {jobs.length === 0 && clips.length === 0 && (
        <div className="flex flex-col items-center pt-8 text-center">
          <img src={logo} alt="" width={192} height={192} className="size-48" />
          <h1 className="text-3xl font-bold">What are we downloading?</h1>
          <p className="mt-1 text-soft">Videos, photos and every slide of a carousel.</p>
        </div>
      )}
      <IntakePanel />

      {jobs.length > 10 && (
        <label className="relative block">
          <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-soft" />
          <input className="field !pl-9" placeholder="Search downloads" aria-label="Search downloads" value={query} onChange={(e) => setQuery(e.target.value)} />
        </label>
      )}

      {running.length + queued.length > 0 && (
        <Section title={`Downloading ${running.length}, ${finished} of ${current.length} finished`}>
          {rows(running)}
          {queued.length > 0 && (
            <>
              <button className="btn mt-2 w-full" aria-expanded={showQueued} onClick={() => setShowQueued(!showQueued)}>
                {queued.length} waiting, {showQueued ? "hide" : "show"}
              </button>
              {showQueued && rows(queued.slice(0, 50))}
              {showQueued && queued.length > 50 && <p className="py-2 text-center text-sm text-soft">and {queued.length - 50} more</p>}
            </>
          )}
        </Section>
      )}

      {failed.length > 0 && (
        <Section title={`${failed.length} didn't work`} tone="text-bad"
          actions={<>
            {retryable.length > 0 && <TextButton disabled={retrying} onClick={() => void retryAll()}>Retry failed</TextButton>}
            <TextButton onClick={() => void clear(failed)}>Clear</TextButton>
            <TextButton onClick={() => setShowFailed(!showFailed)}>{showFailed ? "Hide" : "Show"}</TextButton>
          </>}>
          {showFailed && rows(showAllFailed || q ? failed : failed.slice(0, PREVIEW))}
          {showFailed && !q && failed.length > PREVIEW && (
            <button className="btn mt-2 w-full" onClick={() => setShowAllFailed(!showAllFailed)}>
              {showAllFailed ? "Show fewer" : `Show all ${failed.length}`}
            </button>
          )}
        </Section>
      )}

      {clips.length > 0 && (
        <Section title={`Clips, ${clips.length}`}>
          <ul className="divide-y divide-edge/70">{clips.slice(0, PREVIEW).map((r) => <ClipRow key={r.id} run={r} />)}</ul>
          {clips.length > PREVIEW && <p className="py-2 text-center text-sm text-soft">Older clips are in your downloads folder, under clips.</p>}
        </Section>
      )}

      {done.length > 0 && (
        <Section title={`Done, ${done.length}`}
          actions={<>
            {ready.length > 1 && <SaveButton className={linkStyle} label="ZIP all" path={`/api/zip?job_ids=${ready.map((j) => j.id).join(",")}`}
              filename="downloads.zip">ZIP all</SaveButton>}
            <TextButton onClick={() => void clear(done)}>Clear done</TextButton>
          </>}>
          {rows(showAll || q ? done : done.slice(0, PREVIEW))}
          {!q && done.length > PREVIEW && (
            <button className="btn mt-2 w-full" onClick={() => setShowAll(!showAll)}>
              {showAll ? "Show fewer" : `Show all ${done.length}`}
            </button>
          )}
        </Section>
      )}
      {q && found.length === 0 && <p className="text-center text-soft">No downloads match “{query}”.</p>}
    </div>
  );
}

const linkStyle = "rounded-md px-2 py-1 text-sm font-medium text-soft transition-transform duration-150 ease-out hover:bg-raise hover:text-ink active:scale-[0.97]";

function TextButton({ onClick, disabled, children }: { onClick: () => void; disabled?: boolean; children: ReactNode }) {
  return <button className={linkStyle} disabled={disabled} onClick={onClick}>{children}</button>;
}

function Section({ title, tone = "text-ink", actions, children }: { title: string; tone?: string; actions?: ReactNode; children?: ReactNode }) {
  return (
    <section>
      <div className="flex items-center gap-1">
        <h2 className={`mr-auto text-base font-semibold ${tone}`}>{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  );
}
