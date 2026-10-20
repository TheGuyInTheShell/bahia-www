from typing import TypeVar

from core.lib.decorators.exceptions import BaseError
from core.lib.decorators.exceptions import ServiceResult as CoreServiceResult

T = TypeVar("T")


class AutomationError(BaseError):
    message = "An automations error occurred."
    code = "AUTOMATIONS_ERROR"
    status_code = 400


class AutomationNotFoundError(AutomationError):
    message = "Automation not found."
    code = "automation_not_found"
    status_code = 404


class AutomationForbiddenError(AutomationError):
    message = "Automation belongs to another owner."
    code = "automation_forbidden"
    status_code = 403


class DraftInvalidError(AutomationError):
    message = "Draft definition is invalid."
    code = "draft_invalid"
    status_code = 422


class DraftNotFoundError(AutomationError):
    message = "This automation has no draft saved yet."
    code = "draft_not_found"
    status_code = 404


class DraftRevisionConflictError(AutomationError):
    """Optimistic concurrency guard: someone else wrote the draft first."""

    message = "The draft changed since it was loaded."
    code = "draft_revision_conflict"
    status_code = 409

    def __init__(self, current_revision: int = 0) -> None:
        super().__init__()
        self.current_revision = current_revision


class VersionNotSupportedError(AutomationError):
    message = "Graph schema version is not supported."
    code = "version_not_supported"
    status_code = 422


class VersionNotFoundError(AutomationError):
    message = "Automation version not found."
    code = "version_not_found"
    status_code = 404


class DuplicateEventError(AutomationError):
    message = "Event was already claimed for this version and trigger."
    code = "duplicate_event"
    status_code = 409


class ExecutionNotFoundError(AutomationError):
    message = "Execution not found."
    code = "execution_not_found"
    status_code = 404


class ExecutionNotCancellableError(AutomationError):
    message = "Execution is already terminal and cannot be cancelled."
    code = "execution_not_cancellable"
    status_code = 409


class ExecutionNodesForbiddenError(AutomationError):
    message = "These traces belong to a different automation."
    code = "execution_nodes_forbidden"
    status_code = 403


class ExecutionQueueFullError(AutomationError):
    """Backpressure: the queue is at capacity, so the run was not accepted."""

    message = "The execution queue is full, try again shortly."
    code = "execution_queue_full"
    status_code = 429


class LiveNotEnabledError(AutomationError):
    message = "Live execution requires a published version with live enabled."
    code = "live_not_enabled"
    status_code = 409


class ExternalTriggerInTestError(AutomationError):
    message = "Test executions only accept explicitly requested manual events."
    code = "external_trigger_in_test"
    status_code = 422


class TemplateNotFoundError(AutomationError):
    message = "Automation template not found."
    code = "template_not_found"
    status_code = 404


class MemberGrantInvalidError(AutomationError):
    message = "The owner cannot be added as a shared member."
    code = "member_grant_invalid"
    status_code = 422


ServiceResult = CoreServiceResult[T]
