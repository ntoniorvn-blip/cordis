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
        self.assertTrue((self.data_dir / "cordis-state.db").is_file())
        self.assertTrue((self.data_dir / "cognition.db").is_file())
        self.assertFalse((self.data_dir / "state.json").exists())
        self.assertFalse((self.data_dir / "focus.json").exists())
        self.assertFalse((self.data_dir / "workflow.json").exists())

    def test_cli_export_writes_json_snapshots(self) -> None:
        self.call("init")
        out_dir = Path(self.tempdir.name) / "export"
        args = [sys.executable, "-m", "cordis_bridge.cli", "--data-dir", str(self.data_dir), "export", "--out-dir", str(out_dir)]
        completed = subprocess.run(args, text=True, capture_output=True, env=self.env, check=False)
        self.assertEqual(completed.returncode, 0)
        result = json.loads(completed.stdout)
        self.assertEqual(result["schema"], "cordis.bridge.v1")
        self.assertTrue((out_dir / "state.json").is_file())
        self.assertTrue((out_dir / "focus.json").is_file())
        self.assertTrue((out_dir / "workflow.json").is_file())

    def test_cli_ingest_imports_bundled_seeds(self) -> None:
        args = [sys.executable, "-m", "cordis_bridge.cli", "--data-dir", str(self.data_dir), "ingest", "--source", "seeds"]
        completed = subprocess.run(
            args, text=True, capture_output=True, env=self.env, check=False
        )
        self.assertEqual(completed.returncode, 0)
        result = json.loads(completed.stdout)
        self.assertEqual(result["schema"], "cordis.ingest.v1")
        self.assertGreater(result["sources"]["seeds"]["added"], 0)
        self.assertEqual(result["sources"]["mne"]["added"], 0)

    def test_cli_uses_json_error_contract(self) -> None:
        code, result = self.call("finish", {"task_id": "missing", "outcome": "failure", "evidence": []})
        self.assertEqual(code, 2)
        self.assertEqual(result["error"]["type"], "validation_error")

    def test_cli_closes_a_workflow_across_processes(self) -> None:
        payload = {
            "task_id": "cli-workflow-test",
            "task": {
                "goal": "Verify the workflow CLI lifecycle",
                "project_id": "cli-test",
                "domain": "software",
                "stakes": "low",
            },
            "scope": {"in": ["cordis-bridge"], "out": []},
            "constraints": ["No network"],
            "acceptance_evidence": [
                {"id": "workflow", "description": "workflow lifecycle passes", "required": True}
            ],
            "known_facts": [{"claim": "the CLI persists local state", "evidence_ids": ["test"]}],
            "unknowns": [],
            "complexity": 0.1,
            "novelty": 0.0,
        }
        code, started = self.call("workflow-begin", payload)
        self.assertEqual(code, 0)
        workflow = started["result"]
        plan = {
            "schema": "cordis.plan.v1",
            "plan_id": "cli-workflow-plan",
            "version": 1,
            "task_id": workflow["task_id"],
            "workflow_id": workflow["workflow_id"],
            "goal": workflow["task"]["goal"],
            "assumptions": [],
            "alternatives_considered": [],
            "completion_gate": ["workflow lifecycle passes"],
            "steps": [
                {
                    "id": "S1",
                    "objective": "Run CLI workflow test",
                    "depends_on": [],
                    "allowed_scope": ["cordis-bridge"],
                    "action_class": "verify",
                    "method": {"recommended": "unittest", "alternatives": []},
                    "tool_policy": {"recommended": ["shell"], "allowed": ["shell"], "forbidden": []},
                    "model_requirements": {"reasoning": 0, "coding": 0, "tool_use": 0, "context_capacity": 0, "review": 0},
                    "required_evidence": ["S1 passes"],
                    "approval_required": False,
                    "retry_limit": 0,
                    "stop_when": ["test fails"],
                    "on_success": "finish",
                    "on_failure": "block",
                }
            ],
        }
        code, active = self.call(
            "workflow-submit-plan", {"workflow_id": workflow["workflow_id"], "plan": plan}
        )
        self.assertEqual(code, 0)
        self.assertEqual(active["result"]["current_step"]["id"], "S1")
        result = {
            "schema": "cordis.step-result.v1",
            "task_id": workflow["task_id"],
            "plan_id": plan["plan_id"],
            "plan_version": 1,
            "step_id": "S1",
            "status": "success",
            "actions": ["Ran CLI test"],
            "observations": [],
            "artifacts": [],
            "evidence": [
                {"kind": "test", "summary": "S1 passes", "passed": True, "acceptance_id": "workflow"}
            ],
            "errors": [],
            "proposed_next": None,
        }
        code, completed = self.call(
            "workflow-submit-step-result",
            {"workflow_id": workflow["workflow_id"], "step_result": result},
        )
        self.assertEqual(code, 0)
        self.assertEqual(completed["result"]["status"], "finished")
        code, closed = self.call("workflow-finish", {"workflow_id": workflow["workflow_id"]})
        self.assertEqual(code, 0)
        self.assertEqual(closed["result"]["status"], "closed")
