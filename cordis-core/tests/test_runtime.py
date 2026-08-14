from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cordis_core import COGNITIVE_IR_SCHEMA, CordisRuntime, CordisValidationError, __version__


class CordisCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.runtime = CordisRuntime(Path(self.tempdir.name) / "cordis-state.json")

    def tearDown(self) -> None:
        self.runtime.close()
        self.tempdir.cleanup()

    def test_package_version_matches_first_release(self) -> None:
        self.assertEqual(__version__, "0.6.0")

    def task(self, strategy_id: str = "import_runtime_dependencies") -> dict:
        return {
            "task": {
                "goal": "Start an HTTP adapter in a clean environment",
                "domain": "software",
                "project_id": "cordis",
                "strategy_id": strategy_id,
                "stakes": "medium",
            },
            "complexity": 0.5,
            "acceptance_evidence": ["clean-environment test passes"],
        }

    @staticmethod
    def failed_evidence() -> list[dict]:
        return [{"kind": "test", "passed": False, "summary": "clean import failed"}]

    @staticmethod
    def passed_evidence() -> list[dict]:
        return [
            {
                "kind": "test",
                "passed": True,
                "summary": "clean import passed",
                "acceptance_id": "criterion-1",
            }
        ]

    def test_strategy_failure_changes_next_preflight(self) -> None:
        first = self.runtime.preflight(self.task())
        self.assertEqual(first["schema"], COGNITIVE_IR_SCHEMA)
        self.assertEqual(first["strategy"]["status"], "available")

        self.runtime.feedback(
            {
                "task_id": first["task"]["id"],
                "outcome": "failure",
                "attribution": "strategy",
                "lesson": "Avoid import-time runtime initialization in reusable modules.",
                "evidence": self.failed_evidence(),
            }
        )

        second = self.runtime.preflight(self.task())
        self.assertEqual(second["strategy"]["status"], "avoid_until_revalidated")
        self.assertIn("repeat_failed_strategy:import_runtime_dependencies", second["strategy"]["avoid"])
        self.assertIn("compare_alternative_strategy", second["strategy"]["prefer"])
        self.assertTrue(second["escalation"]["advisor_required"])
        self.assertEqual(len(second["state"]["relevant_memory"]), 1)

    def test_world_pattern_requires_repeated_evidence(self) -> None:
        for _ in range(2):
            ir = self.runtime.preflight(self.task("external_service_assumption"))
            self.runtime.feedback(
                {
                    "task_id": ir["task"]["id"],
                    "outcome": "failure",
                    "attribution": "world",
                    "lesson": "External dependency availability must be verified at runtime.",
                    "evidence": self.failed_evidence(),
                }
            )

        next_ir = self.runtime.preflight(self.task("external_service_assumption"))
        patterns = next_ir["state"]["relevant_world_patterns"]
        self.assertEqual(len(patterns), 1)
        self.assertEqual(patterns[0]["evidence_count"], 2)
        self.assertGreaterEqual(patterns[0]["confidence"], 0.7)

    def test_high_stakes_without_authorization_is_gated(self) -> None:
        payload = self.task("high_stakes_unapproved")
        payload["task"]["stakes"] = "high"
        ir = self.runtime.preflight(payload)
        self.assertTrue(ir["escalation"]["authorization_required"])
        self.assertEqual(ir["escalation"]["authorization"]["status"], "pending")
        self.assertIn("act_without_authorization", ir["strategy"]["avoid"])
        self.assertIn("request_authorization_before_act", ir["strategy"]["prefer"])

    def test_granted_authorization_passes_the_gate(self) -> None:
        payload = self.task("authorized_high_stakes")
        payload["task"]["stakes"] = "high"
        payload["task"]["authorization"] = {
            "status": "granted",
            "basis": "owner approval",
            "network_profile": "authorized_target_only",
            "allowed_actions": ["read", "change"],
            "denied_actions": ["delete"],
        }
        ir = self.runtime.preflight(payload)
        self.assertFalse(ir["escalation"]["authorization_required"])
        self.assertEqual(ir["escalation"]["authorization"]["status"], "granted")

    def test_seed_promotion_requires_repeated_uncontradicted_success(self) -> None:
        self.runtime.seed_strategy(
            strategy_id="verify_first",
            domain="software",
            project_id="cordis",
            prefer=["verify_assumptions"],
            source_ref="manual-seed-001",
            evidence_ids=["seed-001"],
        )
        key = "cordis:software:verify_first"
        self.assertEqual(self.runtime.status()["strategies"][key]["source"], "seed")
        self.assertEqual(self.runtime.status()["strategies"][key]["promotion_status"], "seed")

        first = self.runtime.preflight(self.task("verify_first"))
        self.runtime.feedback(
            {
                "task_id": first["task"]["id"],
                "outcome": "success",
                "evidence": self.passed_evidence(),
            }
        )
        self.assertEqual(self.runtime.status()["strategies"][key]["promotion_status"], "seed")

        for _ in range(2):
            ir = self.runtime.preflight(self.task("verify_first"))
            self.runtime.feedback(
                {
                    "task_id": ir["task"]["id"],
                    "outcome": "success",
                    "evidence": self.passed_evidence(),
                }
            )
        self.assertEqual(self.runtime.status()["strategies"][key]["promotion_status"], "active")

    def test_strategy_is_quarantined_after_two_failures(self) -> None:
        self.runtime.seed_strategy(
            strategy_id="unreliable_seed",
            domain="software",
            project_id="cordis",
        )
        for _ in range(2):
            ir = self.runtime.preflight(self.task("unreliable_seed"))
            self.runtime.feedback(
                {
                    "task_id": ir["task"]["id"],
                    "outcome": "failure",
                    "attribution": "strategy",
                    "evidence": self.failed_evidence(),
                }
            )
        self.assertEqual(
            self.runtime.status()["strategies"]["cordis:software:unreliable_seed"][
                "promotion_status"
            ],
            "quarantined",
        )

    def test_entropy_detects_strategy_concentration(self) -> None:
        for _ in range(2):
            ir = self.runtime.preflight(self.task("same_path"))
            self.runtime.feedback(
                {
                    "task_id": ir["task"]["id"],
                    "outcome": "success",
                    "attribution": "unknown",
                    "evidence": self.passed_evidence(),
                }
            )
        concentrated = self.runtime.preflight(self.task("same_path"))
        self.assertEqual(concentrated["prediction"]["strategy_entropy"], 0.0)
        self.assertTrue(concentrated["strategy"]["exploration_required"])
        self.assertIn("seek_strategy_diversity", concentrated["strategy"]["prefer"])

    def test_feedback_requires_real_evidence(self) -> None:
        ir = self.runtime.preflight(self.task())
        with self.assertRaises(CordisValidationError):
            self.runtime.feedback(
                {
                    "task_id": ir["task"]["id"],
                    "outcome": "success",
                    "attribution": "unknown",
                    "evidence": [],
                }
            )

    def test_rules_attribute_external_failure_without_a_model(self) -> None:
        ir = self.runtime.preflight(self.task("provider_call"))
        result = self.runtime.feedback(
            {
                "task_id": ir["task"]["id"],
                "outcome": "failure",
                "evidence": [
                    {"kind": "provider", "passed": False, "summary": "service returned 503"}
                ],
            }
        )
        self.assertEqual(result["event"]["attribution"], "world")
        self.assertEqual(result["event"]["attribution_source"], "evidence_kind")

    def test_state_survives_restart(self) -> None:
        ir = self.runtime.preflight(self.task())
        self.runtime.feedback(
            {
                "task_id": ir["task"]["id"],
                "outcome": "failure",
                "attribution": "capability",
                "evidence": self.failed_evidence(),
            }
        )
        restored = CordisRuntime(Path(self.tempdir.name) / "cordis-state.json")
        try:
            next_ir = restored.preflight(self.task())
            self.assertGreater(next_ir["state"]["capability_uncertainty"], 0)
        finally:
            restored.close()

    def test_runtime_initialization_has_no_filesystem_side_effect(self) -> None:
        state_path = Path(self.tempdir.name) / "deferred-state.json"
        CordisRuntime(state_path)
        self.assertFalse(state_path.exists())

    def test_feedback_rejects_outcome_evidence_and_score_conflicts(self) -> None:
        success = self.runtime.preflight(self.task())
        with self.assertRaises(CordisValidationError):
            self.runtime.feedback(
                {
                    "task_id": success["task"]["id"],
                    "outcome": "success",
                    "evidence": self.failed_evidence(),
                }
            )

        failure = self.runtime.preflight(self.task("conflicting_score"))
        with self.assertRaises(CordisValidationError):
            self.runtime.feedback(
                {
                    "task_id": failure["task"]["id"],
                    "outcome": "failure",
                    "outcome_score": 1.0,
                    "evidence": self.failed_evidence(),
                }
            )

    def test_success_must_prove_required_acceptance_criteria(self) -> None:
        ir = self.runtime.preflight(self.task())
        with self.assertRaises(CordisValidationError):
            self.runtime.feedback(
                {
                    "task_id": ir["task"]["id"],
                    "outcome": "success",
                    "evidence": [{"kind": "test", "passed": True, "summary": "passed"}],
                }
            )

    def test_task_id_is_immutable_and_feedback_is_single_use(self) -> None:
        payload = self.task("first")
        payload["task"]["id"] = "fixed-task"
        first = self.runtime.preflight(payload)
        duplicate = self.task("second")
        duplicate["task"]["id"] = "fixed-task"
        with self.assertRaises(CordisValidationError):
            self.runtime.preflight(duplicate)

        self.runtime.feedback(
            {
                "task_id": first["task"]["id"],
                "outcome": "failure",
                "evidence": self.failed_evidence(),
            }
        )
        with self.assertRaises(CordisValidationError):
            self.runtime.feedback(
                {
                    "task_id": first["task"]["id"],
                    "outcome": "failure",
                    "evidence": self.failed_evidence(),
                }
            )

    def test_hint_must_not_conflict_with_evidence(self) -> None:
        ir = self.runtime.preflight(self.task())
        with self.assertRaises(CordisValidationError):
            self.runtime.feedback(
                {
                    "task_id": ir["task"]["id"],
                    "outcome": "failure",
                    "attribution": "strategy",
                    "evidence": [{"kind": "provider", "passed": False, "summary": "returned 503"}],
                }
            )

    def test_world_pattern_requires_independent_observations(self) -> None:
        ir = self.runtime.preflight(self.task("external"))
        self.runtime.feedback(
            {
                "task_id": ir["task"]["id"],
                "outcome": "failure",
                "attribution": "world",
                "lesson": "Provider availability must be checked.",
                "evidence": [
                    {"kind": "provider", "passed": False, "summary": "first", "source_id": "same-run"},
                    {"kind": "provider", "passed": False, "summary": "duplicate", "source_id": "same-run"},
                ],
            }
        )
        self.assertEqual(self.runtime.status()["world_pattern_count"], 0)

        second = self.runtime.preflight(self.task("external"))
        self.runtime.feedback(
            {
                "task_id": second["task"]["id"],
                "outcome": "failure",
                "attribution": "world",
                "lesson": "Provider availability must be checked.",
                "evidence": [{"kind": "provider", "passed": False, "summary": "second", "source_id": "other-run"}],
            }
        )
        self.assertEqual(self.runtime.status()["world_pattern_count"], 1)

    def test_status_makes_failures_and_strategy_state_visible(self) -> None:
        ir = self.runtime.preflight(self.task("visible_failure"))
        self.runtime.feedback(
            {
                "task_id": ir["task"]["id"],
                "outcome": "failure",
                "attribution": "strategy",
                "lesson": "Use a different approach next time.",
                "evidence": self.failed_evidence(),
            }
        )
        status = self.runtime.status()
        self.assertEqual(status["strategies"]["cordis:software:visible_failure"]["failures"], 1)
        self.assertEqual(status["recent_failures"][0]["attribution"], "strategy")

    def test_strategy_and_domain_state_do_not_cross_project_boundaries(self) -> None:
        project_a = self.task("same_strategy")
        project_a["task"]["project_id"] = "project-a"
        failed = self.runtime.preflight(project_a)
        self.runtime.feedback(
            {
                "task_id": failed["task"]["id"],
                "outcome": "failure",
                "attribution": "strategy",
                "evidence": self.failed_evidence(),
            }
        )
        project_b = self.task("same_strategy")
        project_b["task"]["project_id"] = "project-b"
        untouched = self.runtime.preflight(project_b)
        self.assertEqual(untouched["strategy"]["status"], "available")
        self.assertFalse(untouched["escalation"]["advisor_required"])
        self.assertEqual(untouched["prediction"]["strategy_evidence"]["uses"], 0)

    def test_strategy_calibration_changes_next_prediction(self) -> None:
        first = self.runtime.preflight(self.task("miscalibrated"))
        baseline = first["prediction"]["expected_success_probability"]
        self.runtime.feedback(
            {
                "task_id": first["task"]["id"],
                "outcome": "failure",
                "evidence": self.failed_evidence(),
            }
        )
        next_ir = self.runtime.preflight(self.task("miscalibrated"))
        self.assertLess(next_ir["prediction"]["expected_success_probability"], baseline)
        self.assertEqual(next_ir["prediction"]["strategy_evidence"]["uses"], 1)
        self.assertEqual(next_ir["prediction"]["strategy_evidence"]["failures"], 1)

    def test_partial_requires_evidence_of_partial_completion(self) -> None:
        ir = self.runtime.preflight(self.task())
        with self.assertRaises(CordisValidationError):
            self.runtime.feedback(
                {
                    "task_id": ir["task"]["id"],
                    "outcome": "partial",
                    "evidence": self.passed_evidence(),
                }
            )


if __name__ == "__main__":
    unittest.main()
