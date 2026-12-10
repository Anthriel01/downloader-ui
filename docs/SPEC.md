# Downloader UI — Spec

Local app: paste a link (or upload a .txt with many links) -> it finds every video/image behind it
(Instagram/TikTok carousels = each slide separately) and downloads them. Local-first, Supabase-ready.

## Stack
- Backend: Python 3.14, FastAPI, uvicorn, yt-dlp (video, most sites), gallery-dl (image carousels / photo posts), ffmpeg (system, already installed).
- Frontend: Vite + React + TypeScript + Tailwind (built output is served by the backend in prod: `backend/app/static`).
- Layout: `backend/` (package `app`), `frontend/`, `docs/`.

## SOLID architecture (backend) — mandatory
- `domain/`: pure dataclasses/enums (Job, MediaItem, JobStatus, MediaKind, Quality, Settings). No I/O imports.
- `ports/` (typing.Protocol, small interfaces — ISP): `Extractor` (supports(url), resolve(url, opts) -> ResolvedSource, download(item, dest, progress_cb)),
  `JobRepository` (add/get/list/update/delete), `EventPublisher` (publish(job)), `SettingsStore`, `FileOpener`, `Clock`.
- `adapters/`: `YtDlpExtractor`, `GalleryDlExtractor`, `InMemoryJobRepository` + `SqliteJobRepository` (default, file in `data/`), `JsonSettingsStore`, `SseEventBroker`, `WindowsFileOpener`.
  A future `SupabaseJobRepository` must be addable without touching services (OCP, DIP).
- `services/`: `ExtractorRegistry` (ordered chain; picks first extractor that supports and succeeds, falls back to next — e.g. gallery-dl for IG photo carousels when yt-dlp finds no video),
  `LinkParser` (txt/pasted text -> deduped valid URLs, ignores blank/comment lines, extracts URLs from messy text), `JobService` (create/cancel/retry/delete), `DownloadWorker` (bounded concurrency via asyncio + threads, cancellable),
  `ZipService`.
- `api/`: thin FastAPI routers, DI via `Depends` wired in one composition root (`app/container.py`). No business logic in routers.
- Each class single responsibility; depend on ports not concretes; new site support = new Extractor, no edits to existing code.
- Cookies: optional `cookies_browser` setting (chrome/edge/firefox) or `cookies_file` passed to yt-dlp/gallery-dl for login-walled posts. Never log or commit cookies.
- Tests: pytest for LinkParser, ExtractorRegistry (fake extractors), JobService, repositories, API (httpx TestClient with fakes). No network in tests.

## API contract (frontend depends on this EXACTLY)
All JSON, prefix `/api`.

- `GET /api/health` -> `{ok:true, ytdlp:"version", gallerydl:"version"|null, ffmpeg:bool}`
- `POST /api/jobs` body `{urls: string[], quality?: "best"|"1080p"|"720p"|"480p"|"audio"}` -> `{batch_id, jobs: Job[], rejected: {line:string, reason:string}[]}`
- `POST /api/jobs/upload` multipart (`file`: .txt, `quality` form field optional) -> same shape as above
- `GET /api/jobs` -> `Job[]` (newest first)
- `GET /api/jobs/{id}` -> `Job`
- `POST /api/jobs/{id}/cancel` | `POST /api/jobs/{id}/retry` -> `Job`
- `DELETE /api/jobs/{id}` -> 204 ; `DELETE /api/jobs?finished=true` -> 204 (clears done/failed/cancelled)
- `GET /api/jobs/{id}/items/{item_id}/file` -> file download (Content-Disposition attachment). Supports HTTP `Range` (206), so it can be a `<video src>`.
- `POST /api/probe` body `{url: string}` -> `{title:string|null, uploader:string|null, platform:string|null, duration_s:number|null, thumbnail:string|null}`. Reads metadata only, no download. Errors: `{detail, code}`; 422 for a bad link (`code:"invalid_url"`, non-http(s)/empty/too long) or an unusable one (`unsupported`, `no_media`, `playlist`, `not_found`); 502 when the site/network fails (`login_required`, `private`, `geo_blocked`, `rate_limited`, `network`, ...). Same cross-origin guard as every POST.
- `GET /api/jobs/{id}/zip` -> zip of all items of the job; `GET /api/zip?job_ids=a,b,c` -> zip of several jobs
- `POST /api/jobs/{id}/open-folder` -> 204 (opens Explorer at the file/folder, local only)
- `GET /api/settings` / `PUT /api/settings` -> `Settings`
- `GET /api/events` Server-Sent Events. First sends one `event: job` per existing job (snapshot), then an `event: job` with full Job JSON on every change. Heartbeat comment every 15 s.

```ts
type JobStatus = "queued"|"resolving"|"downloading"|"processing"|"done"|"failed"|"cancelled";
type ItemStatus = "pending"|"downloading"|"done"|"failed"|"skipped";
interface MediaItem { id:string; kind:"video"|"image"|"audio"; index:number; title:string|null; thumbnail:string|null;
  filename:string|null; size_bytes:number|null; width:number|null; height:number|null; duration_s:number|null;
  status:ItemStatus; progress:number /*0-100*/; error:string|null; download_url:string|null }
interface Job { id:string; batch_id:string; url:string; platform:string|null; status:JobStatus; quality:string;
  title:string|null; uploader:string|null; thumbnail:string|null; progress:number /*0-100 overall*/;
  speed_bps:number|null; eta_s:number|null; items:MediaItem[]; error:string|null; extractor:string|null;
  created_at:string /*ISO*/; finished_at:string|null }
interface Settings { download_dir:string; concurrency:number /*1-6*/; cookies_browser:""|"chrome"|"edge"|"firefox"|"brave";
  cookies_file:string; filename_template:string; save_to_subfolders:boolean }
```
Item `download_url` is `/api/jobs/{id}/items/{item_id}/file` once done. Default `download_dir` = `<repo>/downloads`.

## Frontend (separate, owned by the UI author)
Do not touch `frontend/`. Dev: Vite on :5173 proxies `/api` to the backend on :8787.

## Run
`backend`: `python -m uvicorn app.main:app --port 8787` (reads `MG_*` env vars; serves `app/static` if present).

## Extensions (plugin page)

Two user-supplied scripts become extensions (plus the built-in `video-cut`). SOURCE (read-only, never modify): `C:\Project\referances\downloader-ui\`
(`youtube_popular_videos.py`, `web_app.py` — ignore its UI/HTTP server, only the behaviour; `collect.py`, `baslat.bat`, `templates/` — ignore designs).
Copy their logic into `backend/app/extensions/` and refactor only as much as needed (no import-time `sys.argv` globals, no `print`, progress callbacks, cancellation); keep parsing/behaviour identical.

SOLID: port `Extension` (`manifest` property + `run(params, ctx)`), `ExtensionRegistry` (adding an extension = new class + one registration), `RunRepository` (in-memory + sqlite ok), `ExtensionRunService`. `ctx` offers `log(msg)`, `progress(pct)`, `add_artifact(path)`, `cancelled()`.

### Extensions to ship
1. `popular-videos` ("YouTube popular videos"): params `channel_url` (string, required), `count` (int 1..5000, default 20), `filename` (string, optional). Uses `fetch_popular_videos`. Writes `<download_dir>/linklists/<name>.txt` (one URL per line, safe filename like original `_build_safe_txt_filename`). Result: `{channel_title, found_count, videos:[{index,video_id,url,title,views_text,view_count}]}`.
2. `speech-dataset` ("Speech dataset builder", from collect.py): params `links` (text, required; one per line `URL` or `URL izinli`, `#` comments), `output_name` (string, default "data"). Output under `<download_dir>/datasets/<output_name>/` with the same layout (manifest.jsonl, done.txt, no_transcript.txt, videos/<platform>_<id>/{info.json,source,clips,transcripts,manifest.jsonl}). Uses `cookies_file`/`cookies_browser` from Settings. Result: `{videos:[{url,title,clip_count,transcript_type,status}], total_clips, output_dir}`.

3. `video-cut` ("Video cut"): cut `start..end` out of a finished download or out of a link. Params:
   `{job_id?: string, item_id?: string, url?: string, start: number /*s, >=0*/, end: number /*s, > start*/, mode?: "precise"|"fast" /*default precise*/}`.
   Exactly one source: `job_id`+`item_id` (a `done` item; video or audio) or `url` (http/https, one video, not a playlist).
   - Item: ffmpeg on the local file, the original is never modified. Link: only the section is downloaded (yt-dlp download ranges,
     H.264 <=1080p preferred, cookies from Settings); if that fails for a non-fatal reason, the whole media is downloaded to a temp folder, trimmed, and the temp folder removed.
   - `precise`: frame-exact, re-encoded to H.264/AAC `.mp4` (audio-only sources stay audio: `.m4a`, or `.mp3` for mp3). `fast`: stream copy, no quality loss, keeps the source container;
     it starts at the keyframe at/before `start` (can be a few seconds early), so the clip may be longer than asked.
   - Output `<download_dir>/clips/<title> [mm.ss-mm.ss].<ext>` (sanitized; ` (2)` etc. if the name is taken). The clip is artifact 0.
   - Progress is real (ffmpeg `-progress`). Cancel kills ffmpeg/yt-dlp and deletes partial files.
   - Validation -> HTTP 422 `{detail}` before a run is created: both/no source, `job_id` without `item_id`, non-http(s) url, NaN/Infinity/non-number, `end <= start`,
     clip < 0.1 s, unknown/unfinished item or missing file, image item, range beyond the item's known duration. For links the duration is only known
     after probing, so "beyond the media length", live streams and site errors make the run `failed` with a readable `error`.
     An `end` up to 1 s past the duration is clamped to it.
   - `run.params` (normalized): `{job_id:string|null, item_id:string|null, url:string|null, start:number, end:number, mode:"precise"|"fast"}`.
   - `run.result`: `{filename:string, title:string, duration_s:number, size_bytes:number, start:number, end:number, mode:"precise"|"fast", source:"item"|"url"}`
     (`end` may be clamped; `duration_s` is the real clip length).

### API
- `GET /api/extensions` -> `ExtensionManifest[]`
- `POST /api/extensions/{ext_id}/runs` body `{params:{...}}` -> `Run` (422 `{detail}` for invalid params, 409 for a conflicting active run)
- `GET /api/runs` -> `Run[]` (newest first); `GET /api/runs/{id}`; `POST /api/runs/{id}/cancel`; `DELETE /api/runs/{id}` (204)
- `GET /api/runs/{id}/artifacts/{index}` -> file download (supports HTTP `Range`, usable as `<video src>`); `POST /api/runs/{id}/open-folder` -> 204
- SSE `/api/events` also emits `event: run` with full Run JSON (snapshot first, then changes).

```ts
interface ExtensionField { name:string; label:string; type:"text"|"url"|"number"|"textarea"|"select"; required:boolean; default:string|number|null; help:string|null; min:number|null; max:number|null; placeholder:string|null;
  integer:boolean /*number fields: false allows fractions*/; options:string[]|null /*select fields*/ }
interface ExtensionManifest { id:string; name:string; description:string; fields:ExtensionField[] }
type RunStatus = "queued"|"running"|"done"|"failed"|"cancelled";
interface Run { id:string; ext_id:string; status:RunStatus; params:Record<string,unknown>; progress:number; message:string|null;
  log:string[] /*last 200*/; artifacts:{index:number; name:string; size_bytes:number}[]; result:Record<string,unknown>|null;
  error:string|null; created_at:string; finished_at:string|null }
```
Extension labels/help text in English (matches UI). Extensions need `requests` in requirements.
