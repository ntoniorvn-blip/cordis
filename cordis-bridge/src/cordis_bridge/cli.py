"""JSON-only local command line transport for CORDIS."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable, Mapping

from cordis_core import CordisValidationError
from cordis_memory import CognitiveStore, MemoryValidationError, ingest as ingest_sources
from cordis_runtime import RuntimeValidationError

from .service import BridgeValidationError, CordisService
from .setup import SetupError, setup_claude_code, setup_codex, setup_hermes, setup_opencode


USER_ERRORS = (BridgeValidationError, CordisValidationError, MemoryValidationError, RuntimeValidationError, SetupError)


def _read_json(source: str) -> Mapping[str, Any]:
    try:
        raw = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
        value = json.loads(raw)
    except (OSError, json.JSONDecodeError) as error:
        raise BridgeValidationError(f"unable to read JSON input: {error}") from error
    if not isinstance(value, dict):
        raise BridgeValidationError("JSON input must be one object")
    return value


def _write_json(value: Mapping[str, Any]) -> None:
    sys.stdout.write(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cordis", description="JSON bridge for the CORDIS cognitive runtime")
    parser.add_argument("--data-dir", default=".cordis", help="directory containing CORDIS durable state")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in (
        "begin",
        "query",
        "observe",
        "check-action",
        "finish",
        "workflow-begin",
        "workflow-submit-plan",
        "workflow-submit-step-result",
        "workflow-approve-step",
        "workflow-replan",
        "workflow-finish",
        "workflow-get",
    ):
        command = sub.add_parser(name)
        command.add_argument("input", nargs="?", default="-", help="JSON file path or - for standard input")
    sub.add_parser("status")
    sub.add_parser("init", help="initialize a local CORDIS state directory")
    ingest = sub.add_parser("ingest", help="import Codex memory, MNE memory, and bundled seeds")
    ingest.add_argument(
        "--source",
        choices=("codex", "mne", "seeds", "all"),
        default="all",
        help="source to import (default: all)",
    )
    ingest.add_argument("--codex-memories", help="Codex memories directory override")
    ingest.add_argument("--mne-db", help="Mnemosyne SQLite path override")
    export = sub.add_parser("export", help="write human-readable JSON snapshots of the state database")
    export.add_argument("--out-dir", help="directory for exported JSON snapshots (default: data-dir)")
    setup = sub.add_parser("setup", help="connect CORDIS to a supported host")
    setup.add_argument("host", choices=("codex", "claude-code", "opencode", "hermes", "all"))
    setup.add_argument("--config", help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "setup":
            setups = {
                "codex": lambda: setup_codex(args.config),
                "claude-code": setup_claude_code,
                "opencode": lambda: setup_opencode(args.config),
                "hermes": setup_hermes,
            }
            selected = tuple(setups) if args.host == "all" else (args.host,)
            results = []
            for host in selected:
                result = setups[host]()
                with CordisService(result["state_dir"]) as service:
                    service.initialize()
                result["initialized_data_dir"] = result["state_dir"]
                results.append(result)
            result = {"schema": "cordis.setup.v1", "hosts": results} if args.host == "all" else results[0]
            _write_json(result)
            return 0
        if args.command == "ingest":
            store = CognitiveStore(Path(args.data_dir) / "cognition.db")
            try:
                result = ingest_sources(
                    store,
                    codex_memories_dir=Path(args.codex_memories) if args.codex_memories else None,
                    mne_db=Path(args.mne_db) if args.mne_db else None,
                    include_seeds=args.source in {"seeds", "all"},
                    include_codex=args.source in {"codex", "all"},
                    include_mne=args.source in {"mne", "all"},
                )
            finally:
                store.close()
            result["data_dir"] = str(Path(args.data_dir).resolve())
            _write_json(result)
            return 0
        if args.command == "export":
            with CordisService(args.data_dir) as service:
                result = service.export(args.out_dir)
            _write_json(result)
            return 0
        with CordisService(args.data_dir) as service:
            if args.command == "init":
                service.initialize()
                result = {
                    "schema": "cordis.bridge.v1",
                    "initialized": True,
                    "data_dir": str(service.data_dir),
                    "next": ["cordis status", "cordis-mcp --data-dir .cordis"],
                }
            elif args.command == "status":
                result = service.status()
            else:
                request = _read_json(args.input)
                commands: dict[str, Callable[[Mapping[str, Any]], dict[str, Any]]] = {
                    "begin": service.begin,
                    "query": service.query,
                    "observe": service.observe,
                    "check-action": service.check_action,
                    "finish": service.finish,
                    "workflow-begin": service.workflow_begin,
                    "workflow-submit-plan": service.workflow_submit_plan,
                    "workflow-submit-step-result": service.workflow_submit_step_result,
                    "workflow-approve-step": service.workflow_approve_step,
                    "workflow-replan": service.workflow_replan,
                    "workflow-finish": service.workflow_finish,
                    "workflow-get": service.workflow_get,
                }
                result = commands[args.command](request)
        _write_json(result)
        return 0
    except USER_ERRORS as error:
        _write_json({"error": {"type": "validation_error", "message": str(error)}})
        return 2
    except Exception as error:  # Keep the machine-readable contract even for host failures.
        _write_json({"error": {"type": "internal_error", "message": str(error)}})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
