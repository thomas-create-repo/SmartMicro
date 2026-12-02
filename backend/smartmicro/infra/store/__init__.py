from .connection import StoreConnectionMixin, now
from .events import StoreEventsMixin
from .migrations import StoreMigrationsMixin


class Store(StoreConnectionMixin, StoreMigrationsMixin, StoreEventsMixin):
    """Local durable records; only validated service methods author course documents."""


__all__ = ["Store", "now"]
