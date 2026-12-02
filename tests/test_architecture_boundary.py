"""Architecture guard: the agent/domain layer must not import the gateway.

This mirrors DeerFlow's harness boundary test. The gateway may import the
agent layer, but the reverse import is forbidden. The test is intentionally
AST-based so it does not import application code or start services.
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENT_ROOT = ROOT / "backend" / "smartmicro"
HTTP_ROOT = ROOT / "backend" / "gateway"

BANNED_PREFIXES = (
    "backend.gateway",
    "fastapi",
    "starlette",
)

BANNED_HTTP_IMPORTS = ("backend.smartmicro.infra.store",)
COMPATIBILITY_IMPORTS = ("backend.app", "backend.config")


def _module_name(path: Path) -> str:
    relative = path.relative_to(ROOT).with_suffix("")
    parts = list(relative.parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _resolve_relative(module: str, level: int, imported: str | None) -> str:
    """Resolve ``from ..x import y`` against the file's package."""
    parts = module.split(".") if module else []
    # level=1 is the current package; level=2 is the parent package, etc.
    trim = max(0, level - 1)
    base = parts[:-trim] if trim else parts
    if imported:
        base = base + imported.split(".")
    return ".".join(part for part in base if part)


def _imports(path: Path) -> list[tuple[int, str]]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError:
        return []

    module = _module_name(path)
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                target = _resolve_relative(module, node.level, node.module)
                found.append((node.lineno, target))
                if target == "backend":
                    found.extend((node.lineno, f"backend.{alias.name}") for alias in node.names)
            elif node.module:
                found.append((node.lineno, node.module))
                if node.module == "backend":
                    found.extend((node.lineno, f"backend.{alias.name}") for alias in node.names)
    return found


def _is_banned(target: str) -> bool:
    return any(target == prefix or target.startswith(prefix + ".") for prefix in BANNED_PREFIXES)


class ArchitectureBoundaryTest(unittest.TestCase):
    def test_agent_layer_does_not_import_gateway(self) -> None:
        if not AGENT_ROOT.exists():
            return

        violations: list[str] = []
        for path in sorted(AGENT_ROOT.rglob("*.py")):
            for lineno, target in _imports(path):
                if _is_banned(target):
                    relative = path.relative_to(ROOT).as_posix()
                    violations.append(f"  {relative}:{lineno}  imports {target}")

        self.assertFalse(
            violations,
            "agent layer must not import gateway/fastapi/starlette:\n" + "\n".join(violations),
        )

    def test_gateway_http_layer_does_not_touch_store(self) -> None:
        paths = sorted((HTTP_ROOT / "routers").rglob("*.py")) + sorted((HTTP_ROOT / "middleware").rglob("*.py"))
        violations: list[str] = []
        for path in paths:
            text = path.read_text(encoding="utf-8")
            relative = path.relative_to(ROOT).as_posix()
            if "container.store" in text or "store.db" in text:
                violations.append(f"  {relative}  accesses the store directly")
            for lineno, target in _imports(path):
                if any(target == banned or target.startswith(banned + ".") for banned in BANNED_HTTP_IMPORTS):
                    violations.append(f"  {relative}:{lineno}  imports {target}")
        self.assertFalse(
            violations,
            "gateway routers/middleware must go through services, not store:\n" + "\n".join(violations),
        )

    def test_sql_is_confined_to_store_repositories(self) -> None:
        allowed = ROOT / "backend" / "smartmicro" / "infra" / "store"
        violations: list[str] = []
        for root in (ROOT / "backend" / "smartmicro", ROOT / "backend" / "gateway"):
            for path in sorted(root.rglob("*.py")):
                if path.is_relative_to(allowed):
                    continue
                text = path.read_text(encoding="utf-8")
                if any(marker in text for marker in (".db.execute", ".db.executescript", "store.db")):
                    relative = path.relative_to(ROOT).as_posix()
                    violations.append(f"  {relative}  accesses sqlite directly")

        self.assertFalse(
            violations,
            "SQL belongs in infra/store repositories, not domain or gateway code:\n" + "\n".join(violations),
        )

    def test_compatibility_imports_are_not_used(self) -> None:
        violations: list[str] = []
        for root in (ROOT / "backend", ROOT / "scripts", ROOT / "tests"):
            for path in sorted(root.rglob("*.py")):
                for lineno, target in _imports(path):
                    if target in COMPATIBILITY_IMPORTS:
                        relative = path.relative_to(ROOT).as_posix()
                        violations.append(f"  {relative}:{lineno}  imports {target}")

        self.assertFalse(
            violations,
            "construct AppContainer/create_app instead of importing compatibility shims:\n" + "\n".join(violations),
        )


if __name__ == "__main__":
    unittest.main()
