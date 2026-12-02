from .checks import InspectionChecksMixin
from .lifecycle import InspectionLifecycleMixin


class Inspection(InspectionLifecycleMixin, InspectionChecksMixin):
    """Playwright inspection composed from lifecycle and check mixins."""


__all__ = ["Inspection"]
