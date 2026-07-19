from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


class CordisCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tempdir.name) / ".cordis"
        self.env = dict(os.environ)
        source_paths = [
            str(ROOT / "cordis-bridge" / "src"),
            str(ROOT / "cordis-runtime" / "src"),
            str(ROOT / "cordis-memory" / "src"),
            str(ROOT / "cordis-core" / "src"),
        ]
        self.env["PYTHONPATH"] = os.pathsep.join(source_paths + [self.env.get("PYTHONPATH", "")])

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def call(self, command: str, payload: dict | None = None) -> tuple[int, dict]:
        args = [sys.executable, "-m", "cordis_bridge.cli", "--data-dir", str(self.data_dir), command]
        completed = subprocess.run(
            args,
            input=json.dumps(payload) if payload is not None else None,
            text=True,
            capture_output=True,
            env=self.env,
            check=False,
        )
        return completed.returncode, json.loads(completed.stdout)

    @staticmethod
    def task() -> dict:
        return {
            "task": {
                "goal": "Start an HTTP adapter in a clean environment",
                "domain": "software",
                "project_id": "cli-test",
                "strategy_id": "import_runtime_dependencies",
                "stakes": "medium",
            },
            "complexity": 0.4,
            "acceptance_evidence": ["clean-environment test passes"],
        }

    def test_cli_closes_the_learning_loop_across_processes(self) -> None:
        code, first = self.call("begin", self.task())
        self.assertEqual(code, 0)
        task_id = first["result"]["task_id"]

        code, finished = self.call(
            "finish",
            {
                "task_id": task_id,
                "outcome": "failure",
                "attribution": "strategy",
                "lesson": "Avoid import-time runtime initialization in reusable modules.",
                "evidence": [{"kind": "strategy", "passed": False, "summary": "clean import failed"}],
            },
        )
        self.assertEqual(code, 0)
        self.assertIn("strategy_outcome", finished["result"]["learning"]["state_updates"])

        code, second = self.call("begin", self.task())
        self.assertEqual(code, 0)
        self.assertEqual(second["result"]["cognitive_ir"]["strategy"]["status"], "avoid_until_revalidated")

    def test_cli_init_materializes_three_local_state_stores(self) -> None:
        code, result = self.call("init")
        self.assertEqual(code, 0)
        self.assertTrue(result["initialized"])
        self.assertEqual(result["data_dir"], str(self.data_dir.resolve()))
        self.assertTrue((self.data_dir / "state.json").is_file())
        self.assertTrue((self.data_dir / "cognition.db").is_file())
        self.assertTrue((self.data_dir / "focus.json").is_file())

    def test_cli_uses_json_error_contract(self) -> None:
        code, result = self.call("finish", {"task_id": "missing", "outcome": "failure", "evidence": []})
        self.assertEqual(code, 2)
        self.assertEqual(result["error"]["type"], "validation_error")
