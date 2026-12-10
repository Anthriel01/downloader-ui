import pytest

from app.adapters import InMemoryJobRepository, InMemoryRunRepository, SqliteJobRepository, SqliteRunRepository
from app.domain import Artifact, ItemStatus, Job, JobStatus, MediaItem, MediaKind, Quality, Run, RunStatus


@pytest.fixture(params=["memory", "sqlite"])
def job_repo(request, tmp_path):
    if request.param == "memory":
        yield InMemoryJobRepository()
    else:
        repo = SqliteJobRepository(tmp_path / "t.db")
        yield repo
        repo.close()


@pytest.fixture(params=["memory", "sqlite"])
def run_repo(request, tmp_path):
    if request.param == "memory":
        yield InMemoryRunRepository()
    else:
        repo = SqliteRunRepository(tmp_path / "t.db")
        yield repo
        repo.close()


def _job(i: int, created: str = "2026-01-01T00:00:00Z") -> Job:
    return Job(id=f"j{i}", batch_id="b", url=f"https://x/{i}", quality=Quality.P720, created_at=created,
               items=[MediaItem(id=f"i{i}", kind=MediaKind.IMAGE, index=1, source={"file_url": "u"},
                                status=ItemStatus.DONE, file_path="C:/x.jpg")])


def test_crud_roundtrip(job_repo):
    job_repo.add(_job(1))
    got = job_repo.get("j1")
    assert got.quality == Quality.P720 and got.items[0].source == {"file_url": "u"}
    assert got.items[0].file_path == "C:/x.jpg"
    got.status = JobStatus.DONE
    got.title = "Ünïcode ✓"
    job_repo.update(got)
    assert job_repo.get("j1").status == JobStatus.DONE
    assert job_repo.get("j1").title == "Ünïcode ✓"
    job_repo.delete("j1")
    assert job_repo.get("j1") is None
    assert job_repo.list() == []


def test_returns_copies_not_aliases(job_repo):
    j = _job(1)
    job_repo.add(j)
    j.title = "mutated"
    assert job_repo.get("j1").title is None


def test_list_newest_first_with_ties(job_repo):
    job_repo.add(_job(1, "2026-01-01T00:00:00Z"))
    job_repo.add(_job(2, "2026-01-02T00:00:00Z"))
    job_repo.add(_job(3, "2026-01-02T00:00:00Z"))  # same second as j2, inserted later
    assert [j.id for j in job_repo.list()] == ["j3", "j2", "j1"]


def test_sqlite_persists_across_instances(tmp_path):
    r1 = SqliteJobRepository(tmp_path / "p.db")
    r1.add(_job(7))
    r1.close()
    r2 = SqliteJobRepository(tmp_path / "p.db")
    assert r2.get("j7").items[0].id == "i7"
    r2.close()


def test_run_repo(run_repo):
    run = Run(id="r1", ext_id="popular-videos", params={"count": 5})
    run.artifacts.append(Artifact(index=0, name="a.txt", size_bytes=3, path="C:/a.txt"))
    run_repo.add(run)
    got = run_repo.get("r1")
    assert got.artifacts[0].path == "C:/a.txt" and got.params == {"count": 5}
    got.status = RunStatus.DONE
    got.result = {"found_count": 5}
    run_repo.update(got)
    assert run_repo.get("r1").result == {"found_count": 5}
    assert [r.id for r in run_repo.list()] == ["r1"]
    run_repo.delete("r1")
    assert run_repo.get("r1") is None
