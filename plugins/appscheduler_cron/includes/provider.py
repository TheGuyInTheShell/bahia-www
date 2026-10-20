from typing import Any, List, Optional

from apscheduler.jobstores.base import BaseJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from core.config.settings import settings
from core.database import engineSync
from core.lib.base.cron_provider import CronJobInfo, CronProvider


class ApschedulerCronProvider(CronProvider):
    """
    CronProvider backed by APScheduler's AsyncIOScheduler.

    PostgreSQL deployments reuse the project's sync engine. The local Turso
    profile keeps APScheduler's jobstore in its separately configured SQLite
    file. The `apscheduler_jobs` table is created by the jobstore.
    """

    def __init__(
        self,
        jobstore: Optional[BaseJobStore] = None,
        timezone: Optional[str] = None,
    ) -> None:
        self.scheduler = AsyncIOScheduler(timezone=timezone)
        if jobstore is None:
            from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore

            if settings.DB_DRIVER.strip().casefold() == "postgres":
                jobstore = SQLAlchemyJobStore(engine=engineSync)
            else:
                jobstore = SQLAlchemyJobStore(url=settings.SCHEDULER_JOBSTORE_URL)
        self.scheduler.add_jobstore(jobstore)

    def start(self) -> None:
        if not self.scheduler.running:
            self.scheduler.start()

    def shutdown(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    def add_job(
        self,
        func: Any,
        trigger: str,
        job_id: str,
        replace: bool = True,
        name: str = "",
        **trigger_kwargs: Any,
    ) -> CronJobInfo:
        job = self.scheduler.add_job(
            func,
            trigger,
            id=job_id,
            replace_existing=replace,
            name=name or job_id,
            **trigger_kwargs,
        )
        return self._to_info(job)

    def add_cron_job(
        self,
        func: Any,
        job_id: str,
        *,
        name: str = "",
        **cron_kwargs: Any,
    ) -> CronJobInfo:
        return self.add_job(
            func,
            "cron",
            job_id,
            name=name,
            **cron_kwargs,
        )

    def list_jobs(self) -> List[CronJobInfo]:
        return [self._to_info(job) for job in self.scheduler.get_jobs()]

    def search_jobs(
        self,
        *,
        name: str = "",
        job_id: str = "",
        paused: Optional[bool] = None,
    ) -> List[CronJobInfo]:
        jobs = self.list_jobs()
        if name:
            jobs = [j for j in jobs if name.lower() in j.name.lower()]
        if job_id:
            jobs = [j for j in jobs if job_id.lower() in j.job_id.lower()]
        if paused is not None:
            jobs = [j for j in jobs if j.paused is paused]
        return jobs

    def find_job(self, job_id: str) -> Optional[CronJobInfo]:
        job = self.scheduler.get_job(job_id)
        return self._to_info(job) if job else None

    def remove_job(self, job_id: str) -> bool:
        if self.scheduler.get_job(job_id) is None:
            return False
        self.scheduler.remove_job(job_id)
        return True

    def pause_job(self, job_id: str) -> bool:
        job = self.scheduler.get_job(job_id)
        if job is None:
            return False
        self.scheduler.pause_job(job_id)
        return True

    def resume_job(self, job_id: str) -> bool:
        job = self.scheduler.get_job(job_id)
        if job is None:
            return False
        self.scheduler.resume_job(job_id)
        return True

    def _to_info(self, job: Any) -> CronJobInfo:
        next_run_time = job.next_run_time
        return CronJobInfo(
            job_id=job.id,
            name=job.name,
            next_run_time=next_run_time.isoformat() if next_run_time else None,
            paused=next_run_time is None,
            func=getattr(job, "func_ref", str(job.func)),
        )
