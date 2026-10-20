from abc import ABC, abstractmethod
from typing import Any, List, Optional


class CronJobInfo:
    """
    Lightweight, scheduler-agnostic description of a scheduled job.
    """

    def __init__(
        self,
        job_id: str,
        name: str,
        next_run_time: Optional[str],
        paused: bool,
        func: str,
    ) -> None:
        self.job_id = job_id
        self.name = name
        self.next_run_time = next_run_time
        self.paused = paused
        self.func = func

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "name": self.name,
            "next_run_time": self.next_run_time,
            "paused": self.paused,
            "func": self.func,
        }


class CronProvider(ABC):
    """
    Abstract base class for all cron/scheduler providers.

    Implementations wrap a scheduler (e.g. APScheduler AsyncIOScheduler) and
    expose job management: create, list, search, find, remove, pause, resume.
    Persistence is the responsibility of the underlying scheduler's jobstore.
    """

    @abstractmethod
    def start(self) -> None:
        ...

    @abstractmethod
    def shutdown(self) -> None:
        ...

    @abstractmethod
    def add_job(
        self,
        func: Any,
        trigger: str,
        job_id: str,
        replace: bool = True,
        name: str = "",
        **trigger_kwargs: Any,
    ) -> CronJobInfo:
        ...

    @abstractmethod
    def add_cron_job(
        self,
        func: Any,
        job_id: str,
        *,
        name: str = "",
        **cron_kwargs: Any,
    ) -> CronJobInfo:
        ...

    @abstractmethod
    def list_jobs(self) -> List[CronJobInfo]:
        ...

    @abstractmethod
    def search_jobs(
        self,
        *,
        name: str = "",
        job_id: str = "",
        paused: Optional[bool] = None,
    ) -> List[CronJobInfo]:
        ...

    @abstractmethod
    def find_job(self, job_id: str) -> Optional[CronJobInfo]:
        ...

    @abstractmethod
    def remove_job(self, job_id: str) -> bool:
        ...

    @abstractmethod
    def pause_job(self, job_id: str) -> bool:
        ...

    @abstractmethod
    def resume_job(self, job_id: str) -> bool:
        ...
