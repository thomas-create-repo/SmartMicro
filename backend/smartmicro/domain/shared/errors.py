"""Domain errors shared by the agent/domain layer.

This module must stay dependency-free: both ``courses`` and the gateway import
it, so importing anything else here would create cycles.
"""


class DomainError(Exception):
    def __init__(self, code: str, message: str):
        self.code, self.message = code, message
        super().__init__(message)


def fail(code: str, message: str):
    raise DomainError(code, message)
