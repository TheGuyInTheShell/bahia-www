import os

from fastapi import FastAPI

from core.lib.register.plugin import Plugin


class ApschedulerCron(Plugin):
    """
    Bridge plugin exposing the APScheduler-based cron scheduler on
    `app.state.CRON`. Activated when CRON_DRIVER == "APSCHEDULER" (default).
    """

    def __init__(self, app: FastAPI) -> None:
        self.app = app
        self.is_active: bool = (
            os.environ.get("CRON_DRIVER", "APSCHEDULER").upper() == "APSCHEDULER"
        )

    async def init(self) -> None:
        if not self.is_active:
            print("ℹ️ Cron driver is not APSCHEDULER. Skipping initialization.")
            return

        try:
            from .includes.provider import ApschedulerCronProvider

            provider = ApschedulerCronProvider()
            provider.start()
            self.app.state.CRON = provider
            print("✅ ApschedulerCronProvider registered on app.state.CRON")
        except Exception as e:
            print(f"⚠️ Cron Plugin failed to initialize: {e}")

    async def terminate(self) -> None:
        provider = getattr(self.app.state, "CRON", None)
        if provider is not None:
            try:
                provider.shutdown()
            except Exception as e:
                print(f"⚠️ Cron Plugin failed to terminate gracefully: {e}")
