"""Verify repository-level invariants required for a CORDIS release."""

from __future__ import annotations

import sys
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 compatibility
    tomllib = None


ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("cordis-core", "cordis-memory", "cordis-runtime", "cordis-bridge", "cordis")


def fail(message: str) -> None:
    raise SystemExit(f"release check failed: {message}")


def project_version(pyproject: Path) -> str:
    text = pyproject.read_text(encoding="utf-8")
    if tomllib is not None:
        return tomllib.loads(text)["project"]["version"]

    in_project = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("[") and line.endswith("]"):
            in_project = line == "[project]"
            continue
        if in_project and line.startswith("version"):
            _, separator, value = line.partition("=")
            if separator and value.strip().startswith(('"', "'")):
                return value.strip().strip('"\'')
    fail(f"missing [project].version in {pyproject.relative_to(ROOT)}")


def main() -> int:
    versions = {}
    for package in PACKAGES:
        pyproject = ROOT / package / "pyproject.toml"
        if not pyproject.is_file():
            fail(f"missing {pyproject.relative_to(ROOT)}")
        versions[package] = project_version(pyproject)
        if not (ROOT / package / "LICENSE").is_file():
            fail(f"missing {package}/LICENSE")
    if len(set(versions.values())) != 1:
        fail(f"package versions differ: {versions}")

    for name in ("README.md", "LICENSE", "CHANGELOG.md", "SECURITY.md", ".github/workflows/ci.yml"):
        if not (ROOT / name).is_file():
            fail(f"missing {name}")

    wheel_dir = ROOT / "outputs" / "wheels"
    distribution_names = {**{package: package for package in PACKAGES}, "cordis": "cordis-ai"}
    expected = {
        f"{distribution_names[package].replace('-', '_')}-{versions[package]}-py3-none-any.whl"
        for package in PACKAGES
    }
    actual = {wheel.name for wheel in wheel_dir.glob("*.whl")}
    missing = expected - actual
    if missing:
        fail(f"missing wheel artifacts: {sorted(missing)}")

    print(f"release checks passed for CORDIS {next(iter(set(versions.values())))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
