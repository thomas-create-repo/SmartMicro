"""Compatibility surface for older tests and acceptance scripts.

Production code uses :func:`backend.gateway.main.create_app`. This module keeps
the module-level names that existing tests and scripts import while the gateway
itself stays free of import-time service construction.
"""

from .gateway.container import AppContainer
from .gateway.main import create_app

container = AppContainer()
store = container.store
courses = container.courses
providers = container.providers
inspection = container.inspection
narration = container.narration
runtime = container.runtime
classrooms = container.classrooms
classroom_runtime = container.classroom_runtime
app = create_app(container)
