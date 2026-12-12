import asyncio
import io
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.events import sse_stream
from app.domain import ItemStatus, MediaKind
from app.main import create_app
from conftest import FakeExtractor, make_container, wait_sync


@pytest.fixture
def setup(tmp):
    ex = FakeExtractor(items=[MediaKind.VIDEO, MediaKind.IMAGE])
    c = make_container(tmp, [ex])
    app = create_app(c, static_dir=None)
    with TestClient(app) as client:
        yield client, c, ex


def _wait_done(client, job_id):
    wait_sync(lambda: client.get(f"/api/jobs/{job_id}").json()["status"] in ("done", "failed", "cancelled"))
    return client.get(f"/api/jobs/{job_id}").json()


JOB_KEYS = {"id", "batch_id", "url", "platform", "status", "quality", "title", "uploader", "thumbnail", "progress",
            "speed_bps", "eta_s", "items", "error", "extractor", "created_at", "finished_at", "data_saver"}
ITEM_KEYS = {"id", "kind", "index", "title", "thumbnail", "filename", "size_bytes", "width", "height", "duration_s",
             "status", "progress", "error", "delivered", "download_url"}


def test_health(setup):
    client, _, _ = setup
    body = client.get("/api/health").json()
    assert body["ok"] is True and isinstance(body["ytdlp"], str) and "gallerydl" in body
    assert isinstance(body["ffmpeg"], bool)


def test_create_list_get_and_shapes(setup):
    client, _, _ = setup
    r = client.post("/api/jobs", json={"urls": ["https://a.example/1 junk", "nonsense", "https://a.example/1"],
                                       "quality": "720p"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"batch_id", "jobs", "rejected", "reused"}
    assert len(body["jobs"]) == 1 and body["jobs"][0]["quality"] == "720p"
    assert set(body["jobs"][0]) == JOB_KEYS
    assert {x["reason"] for x in body["rejected"]} == {"No link found", "Duplicate link"}
    jid = body["jobs"][0]["id"]
    job = _wait_done(client, jid)
    assert job["status"] == "done" and len(job["items"]) == 2
    assert set(job["items"][0]) == ITEM_KEYS
    assert job["items"][0]["download_url"] == f"/api/jobs/{jid}/items/{job['items'][0]['id']}/file"
    assert [j["id"] for j in client.get("/api/jobs").json()] == [jid]
    assert client.get("/api/jobs/nope").status_code == 404


def test_invalid_quality_rejected(setup):
    client, _, _ = setup
    assert client.post("/api/jobs", json={"urls": ["https://a.example/1"], "quality": "4k"}).status_code == 422


def test_upload_txt(setup):
    client, _, _ = setup
    content = "﻿# comment\nhttps://a.example/1\nhttps://a.example/2\n\nrubbish line\n".encode("utf-8")
    r = client.post("/api/jobs/upload", files={"file": ("links.txt", content, "text/plain")},
                    data={"quality": "audio"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [j["url"] for j in body["jobs"]] == ["https://a.example/1", "https://a.example/2"]
    assert all(j["quality"] == "audio" for j in body["jobs"])
    assert body["rejected"] == [{"line": "rubbish line", "reason": "No link found"}]
    bad = client.post("/api/jobs/upload", files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert bad.status_code == 415


def test_file_download_zip_and_open_folder(setup):
    client, c, _ = setup
    jid = client.post("/api/jobs", json={"urls": ["https://a.example/1"]}).json()["jobs"][0]["id"]
    job = _wait_done(client, jid)
    item = job["items"][0]
    r = client.get(item["download_url"])
    assert r.status_code == 200 and r.content == b"x" * 101
    assert r.headers["content-disposition"].startswith("attachment")
    z = client.get(f"/api/jobs/{jid}/zip")
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert sorted(names) == ["file 1.mp4", "file 2.jpg"]
    jid2 = client.post("/api/jobs", json={"urls": ["https://a.example/2"]}).json()["jobs"][0]["id"]
    _wait_done(client, jid2)
    multi = zipfile.ZipFile(io.BytesIO(client.get(f"/api/zip?job_ids={jid},{jid2}").content)).namelist()
    assert len(multi) == 4 and all("/" in n for n in multi)
    assert client.post(f"/api/jobs/{jid}/open-folder").status_code == 204
    assert c.opener.opened


def test_path_traversal_guard(setup, tmp):
    client, c, _ = setup
    jid = client.post("/api/jobs", json={"urls": ["https://a.example/1"]}).json()["jobs"][0]["id"]
    _wait_done(client, jid)
    secret = tmp / "secret.txt"
    secret.write_text("top secret")
    job = c.jobs_repo.get(jid)
    job.items[0].file_path = str(Path(job.output_dir) / ".." / ".." / "secret.txt")
    c.jobs_repo.update(job)
    r = client.get(f"/api/jobs/{jid}/items/{job.items[0].id}/file")
    assert r.status_code == 404 and "secret" not in r.text


def test_cancel_retry_delete(setup):
    client, c, ex = setup
    ex.slow = 2.0
    jid = client.post("/api/jobs", json={"urls": ["https://a.example/1"]}).json()["jobs"][0]["id"]
    wait_sync(lambda: ex.started.is_set())
    r = client.post(f"/api/jobs/{jid}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    ex.slow = 0
    assert client.post(f"/api/jobs/{jid}/retry").json()["status"] == "queued"
    assert _wait_done(client, jid)["status"] == "done"
    assert client.delete(f"/api/jobs/{jid}").status_code == 204
    assert client.get(f"/api/jobs/{jid}").status_code == 404
    client.post("/api/jobs", json={"urls": ["https://a.example/9"]})
    wait_sync(lambda: all(j["status"] == "done" for j in client.get("/api/jobs").json()))
    assert client.delete("/api/jobs?finished=true").status_code == 204
    assert client.get("/api/jobs").json() == []


def test_retry_running_job_conflicts(setup):
    client, _, ex = setup
    ex.slow = 2.0
    jid = client.post("/api/jobs", json={"urls": ["https://a.example/1"]}).json()["jobs"][0]["id"]
    wait_sync(lambda: ex.started.is_set())
    assert client.post(f"/api/jobs/{jid}/retry").status_code == 409
    client.post(f"/api/jobs/{jid}/cancel")


def test_settings_get_put(setup):
    client, _, _ = setup
    s = client.get("/api/settings").json()
    assert set(s) == {"download_dir", "concurrency", "cookies_browser", "cookies_file", "filename_template",
                      "save_to_subfolders", "data_saver", "saver_quality", "confirm_above_mb",
                      "keep_after_delivery"}
    r = client.put("/api/settings", json={**s, "concurrency": 4, "cookies_browser": "firefox"})
    assert r.status_code == 200 and r.json()["concurrency"] == 4 and r.json()["cookies_browser"] == "firefox"
    assert client.put("/api/settings", json={"concurrency": 9}).status_code == 422
    assert client.put("/api/settings", json={"cookies_browser": "opera"}).status_code == 422
    assert client.put("/api/settings", json={"filename_template": "../x.%(ext)s"}).status_code == 422


def test_cross_origin_writes_refused(setup):
    client, _, _ = setup
    url_body = {"urls": ["https://a.example/1"]}
    assert client.post("/api/jobs", json=url_body, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/jobs", json=url_body, headers={"Origin": "null"}).status_code == 403
    assert client.post("/api/jobs", json=url_body, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.put("/api/settings", json={}, headers={"Origin": "http://localhost:3000"}).status_code == 403
    assert client.post("/api/jobs", json=url_body, headers={"Origin": "http://localhost:5173"}).status_code == 200
    assert client.post("/api/jobs", json=url_body, headers={"Origin": "http://127.0.0.1:5173"}).status_code == 200
    assert client.post("/api/jobs", json=url_body, headers={"Origin": "http://testserver"}).status_code == 200
    # reads are fine (the browser will not let a foreign page read them without CORS)
    assert client.get("/api/jobs", headers={"Origin": "https://evil.example"}).status_code == 200
    # DNS rebinding: unknown Host header
    assert client.get("/api/health", headers={"Host": "evil.example"}).status_code == 400


def test_sse_snapshot_then_live_event(tmp):
    c = make_container(tmp)

    async def scenario():
        await c.start()
        res = c.job_service.create_from_text(["https://a.example/1"], __import__("app.domain").domain.Quality.BEST)
        jid = res.jobs[0].id
        while not c.job_service.get(jid).is_terminal:
            await asyncio.sleep(0.01)
        disconnected = False

        async def is_disc():
            return disconnected

        gen = sse_stream(c, is_disc, heartbeat_s=0.05)
        chunks = [await gen.__anext__() for _ in range(2)]  # retry + snapshot
        # live change after the snapshot
        c.job_service.retry(jid)
        live = await asyncio.wait_for(gen.__anext__(), 2)
        while live.startswith(":"):
            live = await asyncio.wait_for(gen.__anext__(), 2)
        hb = None
        disconnected = False
        await c.stop()
        await gen.aclose()
        return chunks, live, hb

    chunks, live, _ = asyncio.run(scenario())
    assert chunks[0].startswith("retry:")
    assert chunks[1].startswith("event: job\ndata: ")
    snap = json.loads(chunks[1].split("data: ", 1)[1])
    assert snap["status"] == "done"
    assert live.startswith("event: job\n")


def test_sse_heartbeat_and_run_snapshot(tmp):
    c = make_container(tmp)
    from app.domain import Run

    c.runs_repo.add(Run(id="r1", ext_id="x", params={}))

    async def scenario():
        gen = sse_stream(c, lambda: asyncio.sleep(0, result=False), heartbeat_s=0.05)
        out = [await gen.__anext__() for _ in range(3)]
        await gen.aclose()
        return out

    out = asyncio.run(scenario())
    assert out[1].startswith("event: run\n")
    assert out[2] == ": heartbeat\n\n"


def test_sse_route_headers(setup):
    client, _, _ = setup
    # route exists and is registered as SSE (stream itself is tested above)
    paths = client.get("/api/openapi.json").json()["paths"]
    assert "/api/events" in paths


def test_spa_fallback(tmp):
    static = tmp / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<html>spa</html>")
    (static / "assets" / "app.js").write_text("console.log(1)")
    c = make_container(tmp)
    with TestClient(create_app(c, static_dir=static)) as client:
        assert client.get("/").text == "<html>spa</html>"
        assert client.get("/some/client/route").text == "<html>spa</html>"
        assert client.get("/assets/app.js").text == "console.log(1)"
        assert client.get("/api/nope").status_code == 404
        assert client.get("/..%2f..%2fsecret").text == "<html>spa</html>"
