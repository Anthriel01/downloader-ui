# Downloader UI: backend

FastAPI + yt-dlp + gallery-dl. It runs on your own machine and binds to `127.0.0.1` only. See `../docs/SPEC.md` for the API contract.

## Run

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m uvicorn app.main:app --port 8787      # or: .\.venv\Scripts\python -m app
.\.venv\Scripts\python -m pytest                                 # tests, no network
```

ffmpeg (with ffprobe) must be on PATH, or set `MG_FFMPEG` (the exe or its folder). It is used to merge video and audio, to extract audio and to cut clips.
If `app/static/index.html` exists (the built frontend), it is served at `/` with SPA fallback.
API docs are at `/api/docs`. In dev, Vite on :5173 proxies `/api` to :8787.

## Environment variables

| var | default | meaning |
|---|---|---|
| `MG_PORT` | `8787` | port used by `python -m app`. The host is always 127.0.0.1 |
| `MG_DATA_DIR` | `backend/data` | SQLite db (`downloader.db`), `settings.json`, thumbnail cache, temp zips |
| `MG_DOWNLOAD_DIR` | `<repo>/downloads` | default `download_dir` until it is changed in Settings |
| `MG_REPOSITORY` | `sqlite` | `sqlite` or `memory` |
| `MG_FFMPEG` | empty | path to ffmpeg, if it is not on PATH |
| `MG_ALLOWED_ORIGINS` | empty | extra comma-separated origins allowed to send POST/PUT/DELETE (Vite :5173 is always allowed) |
| `MG_ALLOWED_HOSTS` | empty | extra Host header names (loopback names are always allowed) |
| `MG_LOG_LEVEL` | `INFO` | logging level |

## Security model (local app)

- The server binds to loopback only. `python -m app` hard-codes `127.0.0.1`, and uvicorn's default host is also 127.0.0.1.
- `LocalOnlyGuard` middleware:
  - Rejects any Host header that is not a loopback name. This blocks DNS rebinding.
  - Rejects state-changing requests that carry a foreign `Origin`, `Origin: null`, or `Sec-Fetch-Site: cross-site/same-site`.
  - Requests without these headers (curl, scripts) are allowed, because a web page cannot send them that way.
- File endpoints never take paths from the client. Before a file is served, the stored path is resolved and must lie inside the job's or run's output folder.
- Cookies (`cookies_file` / `cookies_browser`) are only passed to yt-dlp and gallery-dl. They are never logged.

## Layout

```
app/
  domain/      pure dataclasses + enums + error vocabulary (no I/O)
  ports/       typing.Protocol interfaces (Extractor, JobRepository, RunRepository, EventPublisher, ...)
  adapters/    yt-dlp, gallery-dl, sqlite/in-memory repos, JSON settings, SSE broker, Explorer opener,
               ffmpeg cutter, yt-dlp prober + section downloader (child process)
  services/    ExtractorRegistry, LinkParser, JobRunner, JobService, DownloadWorker, ZipService,
               ThumbnailService, ExtensionRegistry, ExtensionRunService, ProbeService, JobItemFileLookup
  extensions/  popular-videos, speech-dataset (logic copied from the user's scripts), video-cut
  shared/      Windows-safe filename helpers
  api/         thin routers + LocalOnlyGuard middleware
  container.py composition root (the only place that names concrete adapters)
  main.py      ASGI app (`app`), SPA static serving
```

## Behaviour notes

- **Resolution chain:** the registry tries three extractors in order:
  1. `gallery-dl-posts` claims only posts that can mix photos and videos: Instagram `/p/`, `/reel/`, `/tv/` and stories, plus TikTok `/photo/` links.
     - It returns every slide, so photos are not lost the way they are with yt-dlp.
     - Video slides are fetched as direct CDN files. Entries that gallery-dl hands to ytdl go through yt-dlp, which keeps format and quality selection. Audio-only quality on a video slide also goes through yt-dlp for audio extraction.
     - Direct Instagram CDN mp4s come in one quality only.
  2. `yt-dlp` handles all other sites. It is also the fallback if `gallery-dl-posts` fails, for example on a reel that needs login. If it finds only audio on TikTok or Instagram, the post is treated as a photo post and the next extractor is tried.
  3. `gallery-dl` handles other image galleries and skips the URLs already tried in step 1.

  Every file behind a link becomes its own `MediaItem`. At most 1000 items are resolved per link.
- **Thumbnails:**
  - Instagram, TikTok, Facebook, Threads, Pinterest, VK and Douyin CDNs block hotlinking (CORP headers and expiring signed URLs). For these platforms the `thumbnail` fields are `/api/jobs/{id}/thumbnail` and `/api/jobs/{id}/items/{item_id}/thumbnail`. The backend fetches and caches the image in `data/thumbs`.
  - A downloaded image is served as its own thumbnail.
  - Other platforms, such as YouTube, keep the direct CDN URL.
- **Job status:**
  - Lifecycle: `queued -> resolving -> downloading (-> processing while ffmpeg merges) -> done|failed|cancelled`.
  - If every item fails, the job is `failed`. If only some items fail, the job is `done` and the failed items keep their own `error`.
  - When the app starts, any job or run that was still in progress becomes `failed` with an "Interrupted" error.
- **Cancel:**
  - Cancelling a job stops yt-dlp through its progress hook, kills the gallery-dl subprocess or aborts the HTTP stream, and deletes `.part` files.
  - The concurrency slot is freed immediately. A blocking metadata request that is already running is left to finish in the background, and its result is discarded.
- **Concurrency:** `concurrency` in Settings (1-6) is re-read every time a slot frees up.
- **`filename_template`:** uses yt-dlp syntax and applies to yt-dlp items.
  - It must contain `%(ext)s` and must not contain `:`, `/` or `\`.
  - The resulting quality is added to the name, e.g. `[720p]` or `[audio]`, so a "best" job never reuses an old 480p file.
- **gallery-dl file names:** `<user> [<post id>] NN.ext`. The name is deterministic, so an existing file is reused instead of creating a `(2)` copy.
- **Same target in two jobs:** a per-target lock makes the second job wait, then reuse the finished file instead of sharing a `.part` file. This covers the same link in two batches, and `youtu.be/X` vs `watch?v=X`, which LinkParser also deduplicates.
- **Retry:** keeps items that are already done (if their file still exists) and only redoes the rest.
- **Playlists:** `watch?v=X&list=Y` is treated as one video. Only pure playlist or channel URLs expand.
- **Settings checks:** `PUT /api/settings` returns 422 for a missing `cookies_file` or an unwritable `download_dir`. All validation errors return `{"detail": "<readable text>"}`.
- **Extensions:** number fields must be whole numbers unless the field has `integer: false`; NaN/Infinity are always refused. `select` fields accept only their `options`. `speech-dataset` returns 409 while another active run uses the same `output_name`. Its result also includes `invalid_lines`.
- **Video cut (`video-cut` extension):** see SPEC for params/result. Item source: ffmpeg on the finished file (found through the `MediaFileLookup` port, same folder check as the file endpoint), written to a hidden `clips/.cut-*` temp file and moved to a free name, so the original and existing clips are never overwritten. Link source: a metadata probe first (title, duration, live check), then `python -m yt_dlp --download-sections ... [--force-keyframes-at-cuts]` in a child process, preferring H.264 up to 1080p; ffmpeg `-progress` lines give real progress, and cancel kills the whole process tree (`taskkill /T`) and removes the temp folder. A failed section download (except login/private/geo/not-found/rate-limit/...) falls back to a full download plus a local trim. `precise` re-encodes (libx264 veryfast CRF 20, yuv420p, AAC 192k, faststart); `fast` stream-copies and starts at the previous keyframe.
- **Probe:** `POST /api/probe` reads metadata with yt-dlp (no download, playlists refused, cookies from Settings). Errors are `{detail, code}`: 422 for a bad or unusable link, 502 for site/network failures.
- **Range requests:** item files and run artifacts are served with `Accept-Ranges: bytes` and answer `Range` with 206, so a `<video>` element can seek.
- **Errors:** library errors are mapped to readable messages in `domain/errors.py`: login required, private, geo-blocked, unsupported, rate limited, not found, network, disk full, and so on.
- **API additions** beyond the original SPEC: the two thumbnail endpoints above, `/api/docs`, `POST /api/probe` and the `video-cut` extension (both documented in SPEC).

## Adding an Extractor (new site)

1. Create `app/adapters/my_site.py` with a class that has a `name` attribute and these methods:
   - `supports(url)`
   - `resolve(url, opts, cancelled) -> ResolvedSource`
   - `download(item, dest, progress_cb, opts) -> DownloadResult`

   In `download`, call `progress_cb.update(done, total, speed, eta)` often. It raises `OperationCancelled` once the job is cancelled. Raise `ExtractionError(humanize(msg))` for failures, and `NoMediaFound` or `UnsupportedUrl` to let the next extractor try.
2. Register it in `container.build_container`: `extractors.register(MySiteExtractor(), first=True)`. Order is priority.

Nothing else changes.

## Adding an Extension

1. Create a class with a `manifest` property (`ExtensionManifest` with `ExtensionField`s) and a method `run(params, ctx) -> dict`.
   - `params` arrive already validated: defaults, required, min/max, number/select types.
   - Optional `validate_params(params) -> params` for rules across fields (runs before the run is created; `ValueError` -> HTTP 422).
   - Optional `conflict_key(params) -> str | None`: active runs with the same key are refused with 409.
   - Need other data (e.g. a job's file)? Inject a small port in the constructor, as `video-cut` does with `MediaFileLookup`.
   - `ctx` offers `log(msg)`, `progress(pct)`, `add_artifact(path)` and `cancelled()`.
   - On cancellation, raise `OperationCancelled`.
   - Write output under `Settings.download_dir`. Artifacts outside it are not served.
2. Register it in `container.build_container`: `extensions.register(MyExtension(settings))`.

## Adding a Supabase repository

The ports are `JobRepository` and `RunRepository` in `app/ports/__init__.py`: `add / get / list (newest first) / update / delete`.

1. Use one table per port: `id text primary key, created_at timestamptz, data jsonb`.
2. Store `job.to_record()` in `data` and rebuild with `Job.from_record(data)`. The same applies to `Run`.
3. Implement `SupabaseJobRepository` and `SupabaseRunRepository` in `app/adapters/`, then choose them in `container._job_repository` and `_run_repository`, for example when `MG_REPOSITORY=supabase`.

No service code changes. Keep the anon or service key in an env var such as `MG_SUPABASE_KEY`, never in code.
