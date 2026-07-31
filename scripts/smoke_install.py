"""Install CORDIS from built wheels in a fresh virtual environment."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import venv
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def executable(venv_dir: Path, name: str) -> Path:
    scripts = venv_dir / ("Scripts" if os.name == "nt" else "bin")
    suffix = ".exe" if os.name == "nt" else ""
    return scripts / f"{name}{suffix}"


def run(command: list[str]) -> None:
    completed = subprocess.run(command, cwd=ROOT, check=False)
    if completed.returncode:
        raise SystemExit(completed.returncode)


def distribution_version(dist_dir: Path, requested: str | None) -> str:
    if requested:
        return requested[1:] if requested.startswith("v") else requested
    matches = []
    for wheel in dist_dir.rglob("cordis_ai-*.whl"):
        match = re.fullmatch(r"cordis_ai-(.+)-py3-none-any\.whl", wheel.name)
        if match:
            matches.append(match.group(1))
    if len(set(matches)) != 1:
        raise SystemExit("smoke install failed: unable to determine a single cordis-ai wheel version")
    return matches[0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist-dir", required=True, type=Path)
    parser.add_argument("--version", help="expected package version or v-prefixed Git tag")
    args = parser.parse_args(argv)

    version = distribution_version(args.dist_dir, args.version)
    wheel_dirs = sorted({wheel.parent.resolve() for wheel in args.dist_dir.rglob("*.whl")})
    if len(wheel_dirs) < 7:
        raise SystemExit("smoke install failed: expected wheels for all CORDIS distributions")

    with tempfile.TemporaryDirectory(prefix="cordis-smoke-") as temporary:
        root = Path(temporary)
        environment = root / "venv"
        venv.EnvBuilder(with_pip=True).create(environment)
        python = executable(environment, "python")
        find_links = [item for wheel_dir in wheel_dirs for item in ("--find-links", str(wheel_dir))]
        run([
            str(python),
            "-m",
            "pip",
            "install",
            "--no-index",
            *find_links,
            f"cordis-ai=={version}",
        ])
        run([
            str(python),
            "-c",
            (
                "import cordis_bridge, cordis_core, cordis_memory, cordis_runtime, cordis_planner, cordis_socrates; "
                f"expected = {version!r}; "
                "actual = [cordis_core.__version__, cordis_memory.__version__, "
                "cordis_runtime.__version__, cordis_planner.__version__, cordis_socrates.__version__, cordis_bridge.__version__]; "
                "assert actual == [expected] * 6, actual"
            ),
        ])
        cordis = executable(environment, "cordis")
        run([str(cordis), "--help"])
        state_dir = root / "state"
        run([str(cordis), "--data-dir", str(state_dir), "init"])
        run([str(cordis), "--data-dir", str(state_dir), "status"])
    print(f"clean install smoke test passed for CORDIS {version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
