import asyncio
from pathlib import Path

from app.domain import ExtractionError, ItemStatus, JobStatus, MediaKind, Quality
from conftest import FakeExtractor, make_container, wait_until


def run(coro):
    return asyncio.run(coro)


def _status(c, job_id):
    return c.job_service.get(job_id).status


def test_lifecycle_done_with_progress_events(tmp):
    ex = FakeExtractor(items=[MediaKind.VIDEO, MediaKind.IMAGE])
    c = make_container(tmp, [ex])
    seen: list[str] = []
    orig = c.broker.publish
    c.broker.publish = lambda job: (seen.append(job.status.value), orig(job))[-1]

    async def scenario():
        await c.start()
        res = c.job_service.create_from_text(["https://site.example/a"], Quality.BEST)
        jid = res.jobs[0].id
        await wait_until(lambda: c.job_service.get(jid).is_terminal)
        await c.stop()
        return c.job_service.get(jid)

    job = run(scenario())
    assert job.status == JobStatus.DONE
    assert job.progress == 100
    assert job.extractor == "fake" and job.platform == "fakesite"
    assert [i.status for i in job.items] == [ItemStatus.DONE, ItemStatus.DONE]
    assert all(Path(i.file_path).is_file() for i in job.items)
    assert job.items[0].to_public(job.id)["download_url"] == f"/api/jobs/{job.id}/items/{job.items[0].id}/file"
    assert job.finished_at is not None
    for s in ("queued", "resolving", "downloading", "processing", "done"):
        assert s in seen
    assert seen.index("resolving") < seen.index("downloading") < seen.index("done")


def test_one_failing_item_does_not_fail_job(tmp):
    ex = FakeExtractor(items=[MediaKind.IMAGE] * 3, fail_items={2})
    c = make_container(tmp, [ex])

    async def scenario():
        await c.start()
        jid = c.job_service.create_from_text(["https://site.example/a"], Quality.BEST).jobs[0].id
        await wait_until(lambda: c.job_service.get(jid).is_terminal)
        await c.stop()
        return c.job_service.get(jid)

    job = run(scenario())
    assert job.status == JobStatus.DONE
    assert [i.status for i in job.items] == [ItemStatus.DONE, ItemStatus.FAILED, ItemStatus.DONE]
    assert "Login required" in job.items[1].error


def test_all_items_failing_fails_job(tmp):
    c = make_container(tmp, [FakeExtractor(items=[MediaKind.IMAGE] * 2, fail_items={1, 2})])

    async def scenario():
        await c.start()
        jid = c.job_service.create_from_text(["https://site.example/a"], Quality.BEST).jobs[0].id
        await wait_until(lambda: c.job_service.get(jid).is_terminal)
        await c.stop()
        return c.job_service.get(jid)

    job = run(scenario())
    assert job.status == JobStatus.FAILED
    assert "Login required" in job.error


def test_resolve_error_is_human_readable(tmp):
    c = make_container(tmp, [FakeExtractor(fail_resolve=ExtractionError("This content is private.", code="private"))])

    async def scenario():
        await c.start()
        jid = c.job_service.create_from_text(["https://site.example/a"], Quality.BEST).jobs[0].id
        await wait_until(lambda: c.job_service.get(jid).is_terminal)
        await c.stop()
        return c.job_service.get(jid)

    job = run(scenario())
    assert job.status == JobStatus.FAILED and job.error == "This content is private."


def test_cancel_really_stops_and_retry_reruns(tmp):
    ex = FakeExtractor(items=[MediaKind.VIDEO] * 3, slow=1.0)
    c = make_container(tmp, [ex])

    async def scenario():
        await c.start()
        jid = c.job_service.create_from_text(["https://site.example/a"], Quality.BEST).jobs[0].id
        await wait_until(lambda: ex.started.is_set())
        c.job_service.cancel(jid)
        assert _status(c, jid) == JobStatus.CANCELLED
        await asyncio.sleep(0.4)  # worker must notice and stop, without overwriting the state
        calls_after_cancel = ex.download_calls
        await asyncio.sleep(0.3)
        assert ex.download_calls == calls_after_cancel == 1
        assert _status(c, jid) == JobStatus.CANCELLED
        assert c.worker.running_count == 0

        ex.slow = 0
        c.job_service.retry(jid)
        await wait_until(lambda: c.job_service.get(jid).is_terminal)
        await c.stop()
        return c.job_service.get(jid)

    job = run(scenario())
    assert job.status == JobStatus.DONE
    assert ex.resolve_calls == 2
    assert all(i.status == ItemStatus.DONE for i in job.items)


def test_cancel_queued_job_never_runs(tmp):
    ex = FakeExtractor(slow=0.5)
    c = make_container(tmp, [ex], concurrency=1)

    async def scenario():
        await c.start()
        res = c.job_service.create_from_text(["https://a.example/1", "https://a.example/2"], Quality.BEST)
        j1, j2 = (j.id for j in res.jobs)
        await wait_until(lambda: _status(c, j1) == JobStatus.DOWNLOADING)
        assert _status(c, j2) == JobStatus.QUEUED  # bounded concurrency
        c.job_service.cancel(j2)
        await wait_until(lambda: c.job_service.get(j1).is_terminal)
        await asyncio.sleep(0.1)
        await c.stop()
        return c.job_service.get(j1), c.job_service.get(j2)

    a, b = run(scenario())
    assert a.status == JobStatus.DONE
    assert b.status == JobStatus.CANCELLED
    assert ex.resolve_calls == 1


def test_bounded_concurrency(tmp):
    ex = FakeExtractor(slow=0.3)
    c = make_container(tmp, [ex], concurrency=2)
    peak = 0

    async def scenario():
        nonlocal peak
        await c.start()
        res = c.job_service.create_from_text([f"https://a.example/{i}" for i in range(5)], Quality.BEST)
        ids = [j.id for j in res.jobs]
        while not all(c.job_service.get(i).is_terminal for i in ids):
            active = sum(1 for i in ids if c.job_service.get(i).status in
                         (JobStatus.RESOLVING, JobStatus.DOWNLOADING, JobStatus.PROCESSING))
            peak = max(peak, active)
            await asyncio.sleep(0.01)
        await c.stop()

    run(scenario())
    assert peak == 2


def test_audio_quality_skips_images(tmp):
    c = make_container(tmp, [FakeExtractor(items=[MediaKind.VIDEO, MediaKind.IMAGE])])

    async def scenario():
        await c.start()
        jid = c.job_service.create_from_text(["https://a.example/1"], Quality.AUDIO).jobs[0].id
        await wait_until(lambda: c.job_service.get(jid).is_terminal)
        await c.stop()
        return c.job_service.get(jid)

    job = run(scenario())
    assert job.status == JobStatus.DONE
    assert job.items[0].kind == MediaKind.AUDIO and job.items[0].status == ItemStatus.DONE
    assert job.items[1].status == ItemStatus.SKIPPED


def test_delete_and_clear_finished(tmp):
    c = make_container(tmp)

    async def scenario():
        await c.start()
        res = c.job_service.create_from_text(["https://a.example/1", "https://a.example/2"], Quality.BEST)
        await wait_until(lambda: all(c.job_service.get(j.id).is_terminal for j in res.jobs))
        c.job_service.delete(res.jobs[0].id)
        assert len(c.job_service.list()) == 1
        assert c.job_service.clear_finished() == 1
        assert c.job_service.list() == []
        await c.stop()

    run(scenario())


def test_thumbnail_proxied_for_instagram(tmp):
    c = make_container(tmp, [FakeExtractor(items=[MediaKind.IMAGE], platform="instagram")])

    async def scenario():
        await c.start()
        jid = c.job_service.create_from_text(["https://www.instagram.com/p/x/"], Quality.BEST).jobs[0].id
        await wait_until(lambda: c.job_service.get(jid).is_terminal)
        await c.stop()
        return c.job_service.get(jid)

    job = run(scenario())
    assert job.thumbnail == f"/api/jobs/{job.id}/thumbnail"
    assert job.items[0].thumbnail == f"/api/jobs/{job.id}/items/{job.items[0].id}/thumbnail"
    path, ctype = c.thumbnails.get(job, None)
    assert path.read_bytes().startswith(b"\xff\xd8") and ctype == "image/jpeg"
    # a downloaded image serves itself
    path2, _ = c.thumbnails.get(job, job.items[0])
    assert path2 == Path(job.items[0].file_path)


def test_recover_interrupted(tmp):
    c = make_container(tmp)
    from app.domain import Job, JobStatus as S

    c.jobs_repo.add(Job(id="j1", batch_id="b", url="https://a/1", status=S.DOWNLOADING))
    c.jobs_repo.add(Job(id="j2", batch_id="b", url="https://a/2", status=S.DONE))
    assert c.job_service.recover_interrupted() == 1
    j1 = c.job_service.get("j1")
    assert j1.status == S.FAILED and "Interrupted" in j1.error
    assert c.job_service.get("j2").status == S.DONE


def test_deletes_are_broadcast_to_every_client(tmp):
    c = make_container(tmp, [FakeExtractor(items=[MediaKind.VIDEO])])
    removed: list[list[str]] = []
    c.broker.publish_removed = lambda ids: removed.append(list(ids))

    async def scenario():
        await c.start()
        ids = [c.job_service.create_from_text([f"https://site.example/{n}"], Quality.BEST).jobs[0].id for n in "ab"]
        await wait_until(lambda: all(c.job_service.get(i).is_terminal for i in ids))
        c.job_service.delete(ids[0])
        c.job_service.clear_finished()
        await c.stop()
        return ids

    ids = run(scenario())
    assert removed == [[ids[0]], [ids[1]]]


def test_delete_of_missing_job_is_404_and_ignored_by_ui_contract(tmp):
    from fastapi.testclient import TestClient
    from app.main import create_app
    c = make_container(tmp)
    with TestClient(create_app(c, static_dir=None)) as client:
        assert client.delete("/api/jobs/nope").status_code == 404
