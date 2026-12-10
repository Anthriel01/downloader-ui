# Downloader

Local app that finds and downloads every video and photo behind a link, including each slide of an Instagram or TikTok carousel. Upload a `.txt` list to queue many links at once.

Cut a part of any downloaded video or audio on a timeline, or paste one link and press **Cut a part** to download only that range. Clips land in `downloads/clips`.

## Run

Double-click `start.bat` (needs Python 3.12+, Node.js and ffmpeg). The first run installs dependencies and builds the interface, then opens http://127.0.0.1:8787.

Instagram and TikTok often require a signed-in session: open Settings and pick your browser (Firefox works best on Windows) or give a `cookies.txt` path.

## Development

```
backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --port 8787
cd frontend && npm run dev      # http://localhost:5173, proxies /api
cd backend && .venv\Scripts\python.exe -m pytest
```

## Layout

- `backend/app`: domain, ports, adapters, services, api. See `backend/README.md` for adding a site, an extension or a Supabase repository.
- `frontend/src`: ports, adapters, state, components, pages.
- `docs/SPEC.md`: the API contract.

Download only content you have the right to save.
