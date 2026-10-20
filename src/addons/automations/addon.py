"""Automations addon: a self-contained functional unit (spec 020)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, cast

from core.lib.decorators.repositories import Repositories
from core.lib.register.addon import Addon, AddonManifest, validate_manifest
from src.addons.automations.domain.repository import ExecutionRepository
from src.addons.automations.domain.types import JsonObject
from src.addons.automations.manifest import MANIFEST
from src.addons.automations.runtime import intake
from src.addons.automations.runtime.dispatcher import (
    ExecutionDispatcher,
    InMemoryPublisher,
    set_dispatcher,
)
from src.addons.automations.runtime.queue import InMemoryExecutionQueue
from src.addons.automations.runtime.recovery import (
    RecoveryPlan,
    RecoveryQueue,
    RecoveryResult,
    RecoverySource,
    RepositoryRecoverySource,
    apply_recovery_plan,
    scan_recovery_source,
)
from src.addons.automations.runtime.worker import ExecutionWorker

_resolved_manifest, _manifest_error = validate_manifest(
    "automations", cast(dict[str, Any], MANIFEST)
)
if _resolved_manifest is None:
    raise RuntimeError(_manifest_error.reason if _manifest_error else "invalid automations manifest")
manifest = _resolved_manifest


@Repositories(ExecutionRepository)
class AutomationsAddon(Addon):
    ExecutionRepository: ExecutionRepository
    manifest: AddonManifest = manifest
    ready_called: bool = False
    shutdown_called: bool = False
    recovery_source: RecoverySource | None = None
    recovery_queue: RecoveryQueue | None = None
    recovery_plan: RecoveryPlan | None = None
    recovery_result: RecoveryResult | None = None
    execution_queue: InMemoryExecutionQueue | None = None
    dispatcher: ExecutionDispatcher | None = None
    worker: ExecutionWorker | None = None

    def register(self, app: Any, template_provider: Any) -> None:
        # Los nodos y los triggers ya están registrados: el loader importó
        # cada módulo de `manifest["node_modules"]` antes de llegar aquí, y
        # cada uno se registra al importarse. Este método ya no lleva lista.
        from src.addons.automations import menu as _menu

        self.recovery_source = RepositoryRecoverySource(self.ExecutionRepository)
        self.execution_queue = InMemoryExecutionQueue()
        self.recovery_queue = self.execution_queue
        # The controller publishes through the dispatcher, never the queue: the
        # controller must not know which transport is behind it.
        self.dispatcher = ExecutionDispatcher(InMemoryPublisher(self.execution_queue))
        set_dispatcher(self.dispatcher)
    async def recover(self, app: Any = None, now: datetime | None = None) -> None:
        self.recovery_plan = None
        self.recovery_result = None
        # The database may be unavailable at boot (VPN, slow network): the
        # lifecycle marks the state and recovery waits for the next boot.
        if app is not None and getattr(app.state, "database_available", True) is False:
            return
        if self.recovery_source is not None:
            self.recovery_plan = await scan_recovery_source(self.recovery_source, now=now)
            if self.recovery_queue is not None:
                self.recovery_result = await apply_recovery_plan(
                    self.recovery_plan, self.recovery_queue
                )
        # Rows whose original publish was lost stay `queued`; the dispatcher
        # reclaims them instead of leaving them stuck forever.
        if self.dispatcher is not None and self.recovery_plan is not None:
            self.dispatcher.recover_queued(list(self.recovery_plan.enqueue))

    async def ready(self, app: Any = None) -> None:
        # Same channel the recovery already re-enqueues into: a worker with its
        # own queue would orphan every recovered execution.
        from src.addons.automations.runtime.persistence import SqlExecutionStore
        from src.addons.automations.triggers.cron import TRIGGER as CRON_TRIGGER

        cron_provider = getattr(getattr(app, "state", None), "CRON", None)
        if cron_provider is not None:
            CRON_TRIGGER.provider = cron_provider

            async def on_cron(event: JsonObject) -> None:
                await intake.deliver(trigger_type="cron", event=event)

            CRON_TRIGGER.on_event = on_cron

        if self.execution_queue is not None:
            self.worker = ExecutionWorker(
                self.execution_queue,
                self._handler(SqlExecutionStore()),
                dispatcher=self.dispatcher,
            )
            await self.worker.start()
        # After the worker, so a trigger that fires while the index is being
        # rebuilt lands in a queue that is already draining.
        await intake.refresh()
        self.ready_called = True

    def _handler(self, store: Any) -> Any:
        from src.addons.automations.runtime.persistence import build_handler

        return build_handler(store)

    async def shutdown(self, app: Any = None) -> None:
        from src.addons.automations.triggers.cron import TRIGGER as CRON_TRIGGER

        await intake.unsubscribe_schedules()
        intake.clear()
        CRON_TRIGGER.provider = None
        CRON_TRIGGER.on_event = None
        if self.worker is not None:
            await self.worker.stop()
            self.worker = None
        self.draining = True
        self.shutdown_called = True


addon = AutomationsAddon()

__all__ = ["AutomationsAddon", "addon", "manifest"]
