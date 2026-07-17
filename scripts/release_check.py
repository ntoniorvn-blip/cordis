"""Verify repository-level invariants required for a CORDIS release."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("cordis-core", "cordis-memory", "cordis-runtime", "cordis-bridge")


def fail(message: str) -> None:
    raise SystemExit(f"release check failed: {message}")


def main() -> int:
    versions = {}
    for package in PACKAGES:
        pyproject = ROOT / package / "pyproject.toml"
        if not pyproject.is_file():
            fail(f"missing {pyproject.relative_to(ROOT)}")
        metadata = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        versions[package] = metadata["project"]["version"]
        if not (ROOT / package / "LICENSE").is_file():
            fail(f"missing {package}/LICENSE")
    if len(set(versions.values())) != 1:
        fail(f"package versions differ: {versions}")

    for name in ("README.md", "LICENSE", "CHANGELOG.md", "SECURITY.md", ".github/workflows/ci.yml"):
        if not (ROOT / name).is_file():
            fail(f"missing {name}")

    wheel_dir = ROOT / "outputs" / "wheels"
    expected = {f"{package.replace('-', '_')}-{versions[package]}-py3-none-any.whl" for package in PACKAGES}
    actual = {wheel.name for wheel in wheel_dir.glob("*.whl")}
    missing = expected - actual
    if missing:
        fail(f"missing wheel artifacts: {sorted(missing)}")

    print(f"release checks passed for CORDIS {next(iter(set(versions.values())))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
