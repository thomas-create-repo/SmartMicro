from .connection import StoreConnectionMixin, now
from .events import StoreEventsMixin
from .migrations import StoreMigrationsMixin
from .timeline_repo import TimelineRepository


class Store(StoreConnectionMixin, StoreMigrationsMixin, StoreEventsMixin):
    """Local durable records; only validated service methods author course documents."""

    def __init__(self, path, scope=None):
        # Repositories only hold a back-reference; create them before migrations,
        # which may project events through the timeline repository.
        self.timeline_repo = TimelineRepository(self)
        super().__init__(path, scope)


__all__ = ["Store", "now"]
