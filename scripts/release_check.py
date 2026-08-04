"""Verify source, metadata, and artifacts for a CORDIS release."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 compatibility
    tomllib = None


ROOT = Path(__file__).resolve().parents[1]
PACKAGES = {
    "cordis-core": "cordis-core",
    "cordis-memory": "cordis-memory",
    "cordis-runtime": "cordis-runtime",
    "cordis-planner": "cordis-planner",
    "cordis-socrates": "cordis-socrates",
    "cordis-bridge": "cordis-bridge",
    "cordis-capability": "cordis-capability",
    "cordis": "cordis-ai",
}
REQUIRED_ROOT_FILES = (
    "README.md",
    "LICENSE",
    "CHANGELOG.md",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    ".github/workflows/ci.yml",
    ".github/workflows/publish-pypi.yml",
)


def fail(message: str) -> None:
    raise SystemExit(f"release check failed: {message}")


def load_project(pyproject: Path) -> dict[str, object]:
    text = pyproject.read_text(encoding="utf-8")
    if tomllib is not None:
        return tomllib.loads(text)["project"]

    project: dict[str, object] = {}
    urls: dict[str, str] = {}
    section = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line
            continue
        key, separator, value = line.partition("=")
        if not separator:
            continue
        key, value = key.strip(), value.strip()
        if section == "[project.urls]":
            urls[key] = value.strip('"\'')
        elif section == "[project]":
            if key in {"version", "license", "requires-python"}:
                project[key] = value.strip('"\'')
            elif key == "license-files" and "LICENSE" in value:
                project[key] = ["LICENSE"]
            elif key == "authors" and value:
                project[key] = [value]
    project["urls"] = urls
    return project


def normalized_tag(value: str) -> str:
    return value[1:] if value.startswith("v") else value


def expected_artifact_names(distribution: str, version: str) -> tuple[str, str]:
    normalized = distribution.replace("-", "_")
    return (
        f"{normalized}-{version}-py3-none-any.whl",
        f"{normalized}-{version}.tar.gz",
    )


def validate_project(package: str, distribution: str, expected_version: str | None) -> str:
    pyproject = ROOT / package / "pyproject.toml"
    if not pyproject.is_file():
        fail(f"missing {pyproject.relative_to(ROOT)}")
    if not (ROOT / package / "LICENSE").is_file():
        fail(f"missing {package}/LICENSE")

    project = load_project(pyproject)
    version = str(project.get("version", ""))
    if not version:
        fail(f"missing [project].version in {pyproject.relative_to(ROOT)}")
    if expected_version and version != expected_version:
        fail(f"{distribution} version {version} does not match tag {expected_version}")
    if project.get("license") != "MIT":
        fail(f"{distribution} must use SPDX license = 'MIT'")
    if project.get("license-files") != ["LICENSE"]:
        fail(f"{distribution} must include license-files = ['LICENSE']")
    if not project.get("authors"):
        fail(f"{distribution} is missing project authors")
    if project.get("requires-python") != ">=3.10":
        fail(f"{distribution} must declare requires-python = '>=3.10'")
    urls = project.get("urls")
    if not isinstance(urls, dict) or not {"Homepage", "Issues", "Changelog"}.issubset(urls):
        fail(f"{distribution} must declare Homepage, Issues, and Changelog URLs")
    return version


def validate_artifacts(dist_dir: Path, version: str, require_sdist: bool) -> None:
    if not dist_dir.is_dir():
        fail(f"missing distribution directory: {dist_dir}")
    actual = {artifact.name for artifact in dist_dir.rglob("*") if artifact.is_file()}
    for distribution in PACKAGES.values():
        wheel, sdist = expected_artifact_names(distribution, version)
        if wheel not in actual:
            fail(f"missing wheel artifact: {wheel}")
        if require_sdist and sdist not in actual:
            fail(f"missing source artifact: {sdist}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", help="expected release version or v-prefixed Git tag")
    parser.add_argument("--dist-dir", type=Path, help="directory containing built artifacts")
    parser.add_argument("--require-sdist", action="store_true", help="require a source distribution for every package")
    args = parser.parse_args(argv)

    expected_version = normalized_tag(args.version) if args.version else None
    versions = {
        distribution: validate_project(package, distribution, expected_version)
        for package, distribution in PACKAGES.items()
    }
    if len(set(versions.values())) != 1:
        fail(f"package versions differ: {versions}")
    version = next(iter(set(versions.values())))

    for name in REQUIRED_ROOT_FILES:
        if not (ROOT / name).is_file():
            fail(f"missing {name}")
    if args.dist_dir:
        validate_artifacts(args.dist_dir, version, args.require_sdist)

    print(f"release checks passed for CORDIS {version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
