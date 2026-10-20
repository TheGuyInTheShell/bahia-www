"""Unit tests for ApschedulerCronProvider using an in-memory jobstore."""

import pytest

from apscheduler.jobstores.memory import MemoryJobStore

from plugins.appscheduler_cron.includes.provider import ApschedulerCronProvider


@pytest.fixture
async def provider():
    p = ApschedulerCronProvider(jobstore=MemoryJobStore())
    p.start()
    yield p
    p.shutdown()


def sample_job():
    """Placeholder callable — must never run during tests."""


def test_add_and_find_job(provider):
    info = provider.add_cron_job(
        sample_job,
        "cleanup",
        name="Nightly cleanup",
        hour=3,
        minute=0,
    )
    assert info.job_id == "cleanup"
    assert info.name == "Nightly cleanup"
    assert info.func.endswith("sample_job")

    found = provider.find_job("cleanup")
    assert found is not None
    assert found.job_id == "cleanup"
    assert found.next_run_time is not None


def test_add_job_interval(provider):
    info = provider.add_job(sample_job, "interval", "heartbeat", seconds=30)
    assert info.job_id == "heartbeat"
    assert provider.find_job("heartbeat") is not None


def test_list_and_search(provider):
    provider.add_cron_job(sample_job, "cleanup", hour=3, minute=0)
    provider.add_cron_job(sample_job, "report", hour=9, minute=0)

    jobs = provider.list_jobs()
    assert len(jobs) == 2

    assert [j.job_id for j in provider.search_jobs(name="clean")] == ["cleanup"]
    assert [j.job_id for j in provider.search_jobs(job_id="rep")] == ["report"]


def test_pause_and_resume(provider):
    provider.add_cron_job(sample_job, "cleanup", hour=3, minute=0)

    assert provider.pause_job("cleanup") is True
    paused = provider.find_job("cleanup")
    assert paused.paused is True
    assert [j.job_id for j in provider.search_jobs(paused=True)] == ["cleanup"]

    assert provider.resume_job("cleanup") is True
    resumed = provider.find_job("cleanup")
    assert resumed.paused is False


def test_remove_and_missing_job(provider):
    provider.add_cron_job(sample_job, "cleanup", hour=3, minute=0)

    assert provider.remove_job("cleanup") is True
    assert provider.find_job("cleanup") is None
    assert provider.remove_job("cleanup") is False
    assert provider.pause_job("missing") is False
    assert provider.resume_job("missing") is False


def test_replace_existing(provider):
    provider.add_cron_job(sample_job, "cleanup", hour=3, minute=0)
    provider.add_cron_job(sample_job, "cleanup", hour=4, minute=0, replace=True)
    jobs = provider.list_jobs()
    assert len(jobs) == 1
