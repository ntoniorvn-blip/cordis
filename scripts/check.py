"""Run the source-tree CORDIS unit suite without third-party test tooling."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("cordis-core", "cordis-memory", "cordis-runtime", "cordis-planner", "cordis-socrates", "cordis-bridge")


def main() -> int:
    source_paths = [str(ROOT / package / "src") for package in reversed(PACKAGES)]
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join(source_paths + [environment.get("PYTHONPATH", "")])
    for package in PACKAGES:
        command = [sys.executable, "-m", "unittest", "discover", "-s", str(ROOT / package / "tests"), "-v"]
        completed = subprocess.run(command, cwd=ROOT, env=environment, check=False)
        if completed.returncode:
            return completed.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
