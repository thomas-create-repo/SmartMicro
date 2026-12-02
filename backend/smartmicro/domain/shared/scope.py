"""Explicit request identity seam for future multi-tenant routing.

The application is currently local single-user. Services and repositories take a
``Scope`` so that a future tenant can be threaded through without reintroducing
global current-user state or changing domain call sites again.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Scope:
    owner_id: str = "local"
    tenant_id: str = "local"

    @classmethod
    def local(cls) -> Scope:
        return cls()


__all__ = ["Scope"]
