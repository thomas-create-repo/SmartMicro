"""Verified read evidence and per-operation bounds, without model task registration."""

from .run_context_evidence import RunContextEvidenceMixin
from .run_context_operations import RunContextOperationsMixin
from .run_context_shared import WRITE_TOOLS, active_operation, issue_key


class RunContext(RunContextEvidenceMixin, RunContextOperationsMixin):
    def __init__(self, courses):
        self.courses, self.store = courses, courses.store


__all__ = ["RunContext", "WRITE_TOOLS", "active_operation", "issue_key"]
