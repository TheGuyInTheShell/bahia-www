"""
FastAPI dependency to inject the active CronProvider from app.state.CRON.

Usage in any route:

    from core.lib.dependencies.cron import get_cron, CronDep

    @router.get("/jobs")
    async def list_jobs(cron: CronDep):
        ...
"""

from typing import Annotated

from fastapi import Depends, Request

from core.lib.base.cron_provider import CronProvider


def get_cron(request: Request) -> CronProvider:
    """
    Extract the CronProvider instance from the application state.
    Raises RuntimeError if no cron driver has been registered.
    """
    cron: CronProvider | None = getattr(request.app.state, "CRON", None)
    if cron is None:
        raise RuntimeError(
            "No CronProvider registered on app.state.CRON. "
            "Ensure the cron plugin (appscheduler_cron) is active and the "
            "CRON_DRIVER environment variable is set correctly."
        )
    return cron


CronDep = Annotated[CronProvider, Depends(get_cron)]
