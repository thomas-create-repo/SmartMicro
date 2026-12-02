"""Explicit scope plumbing for the future multi-tenant seam."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.gateway.container import AppContainer
from backend.smartmicro.domain.shared.scope import Scope


class ScopeTests(unittest.IsolatedAsyncioTestCase):
    def test_local_scope_is_the_default(self):
        self.assertEqual(Scope.local(), Scope())
        self.assertEqual(Scope.local().owner_id, "local")
        self.assertEqual(Scope.local().tenant_id, "local")

    async def test_container_threads_scope_through_services_and_store(self):
        scope = Scope(owner_id="alice", tenant_id="tenant-a")
        with tempfile.TemporaryDirectory() as temp:
            with patch("backend.smartmicro.infra.config.ROOT", Path(temp)):
                container = AppContainer(scope)
                try:
                    self.assertIs(container.scope, scope)
                    self.assertIs(container.store.scope, scope)
                    self.assertEqual(container.store.owner_id, "alice")
                    self.assertEqual(container.store.tenant_id, "tenant-a")
                    self.assertIs(container.courses.request_scope, scope)
                    self.assertIs(container.sessions.request_scope, scope)
                    self.assertIs(container.media.request_scope, scope)
                    self.assertIs(container.classrooms.request_scope, scope)

                    session = container.store.session()
                    owner = container.store.get("session_owner", session["id"])
                    self.assertEqual(owner["ownerId"], "alice")
                    self.assertTrue(container.store.owned("session", session["id"]))
                finally:
                    await container.close()


if __name__ == "__main__":
    unittest.main()
