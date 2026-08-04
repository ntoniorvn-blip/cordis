"""Minimal JSON CLI for the CORDIS capability index."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .store import CapabilityError, CapabilityIndex


def _emit(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def _index(args: argparse.Namespace) -> CapabilityIndex:
    data_dir = Path(args.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    return CapabilityIndex(data_dir / "capabilities.json")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cordis-capability")
    parser.add_argument("--data-dir", default=".cordis", help="directory for the capability index")
    sub = parser.add_subparsers(dest="command", required=True)

    register = sub.add_parser("register")
    register.add_argument("--name", required=True)
    register.add_argument("--path", default="")
    register.add_argument("--version", default="")
    register.add_argument("--verify-command", default=None)
    register.add_argument("--capability", action="append", default=[])
    register.add_argument("--scope", default="project", choices=("project", "global"))

    detect = sub.add_parser("detect")
    detect.add_argument("--tool", action="append", default=[], help="name=command[:version_flag]")

    sub.add_parser("status")

    require = sub.add_parser("require")
    require.add_argument("name")

    args = parser.parse_args(argv)
    try:
        index = _index(args)
        if args.command == "register":
            _emit(
                index.register(
                    args.name,
                    path=args.path,
                    version=args.version,
                    verify_command=args.verify_command,
                    capabilities=args.capability,
                    scope=args.scope,
                )
            )
        elif args.command == "detect":
            candidates: dict[str, dict] = {}
            for spec in args.tool:
                parts = spec.split(":", 2)
                name = parts[0]
                candidates[name] = {
                    "command": parts[1] if len(parts) > 1 else name,
                    "version_flag": parts[2] if len(parts) > 2 else "--version",
                }
            _emit({"schema": "cordis.capability-index.v1", "results": index.detect(candidates)})
        elif args.command == "status":
            _emit(index.status())
        elif args.command == "require":
            _emit({"schema": "cordis.capability-index.v1", "tool": index.require(args.name)})
        return 0
    except CapabilityError as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
