#!/usr/bin/env python3
"""Report source files that exceed the project size budget.

The budget keeps modules small enough to read in one pass. It is intentionally
generous at the start: the current refactor will split the known large files.
"""

from __future__ import annotations

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Soft/hard limits from docs/refactor-plan.md.
HARD_LIMITS = {
    ".py": 400,
    ".ts": 500,
    ".tsx": 550,
    ".css": 600,
}

# Generated files and large data fixtures are exempt.
ALLOWLIST = {
    "contracts/generated.ts",
    "contracts/schema.json",
}

SKIP_PARTS = {
    ".git",
    ".venv",
    ".uv-cache",
    "__pycache__",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    "dist",
    "data",
}


def source_files() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        if any(part in SKIP_PARTS for part in relative.parts):
            continue
        if path.suffix not in HARD_LIMITS:
            continue
        if relative.as_posix() in ALLOWLIST:
            continue
        if relative.parts and relative.parts[0] == "tests":
            continue
        files.append(relative)
    return sorted(files)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit with status 1 when any file exceeds its hard limit",
    )
    args = parser.parse_args()

    violations: list[tuple[int, int, str]] = []
    for relative in source_files():
        limit = HARD_LIMITS[relative.suffix]
        try:
            lines = len((ROOT / relative).read_text(encoding="utf-8").splitlines())
        except UnicodeDecodeError:
            continue
        if lines > limit:
            violations.append((lines, limit, relative.as_posix()))

    if not violations:
        print("file size: ok")
        return 0

    for lines, limit, name in sorted(violations, reverse=True):
        print(f"{lines:5d} > {limit:4d}  {name}")

    if args.check:
        print(f"\n{len(violations)} file(s) exceed the hard limit.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
