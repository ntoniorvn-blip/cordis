from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cordis_capability import CAPABILITY_INDEX_SCHEMA, CapabilityError, CapabilityIndex


class CapabilityIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.index = CapabilityIndex(Path(self.tempdir.name) / "capabilities.json")

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_register_and_status(self) -> None:
        entry = self.index.register(
            "git",
            path="C:/definitely/not/installed/git.exe",
            version="2.x",
            capabilities=["vcs"],
        )
        self.assertEqual(entry["name"], "git")
        self.assertFalse(entry["available"])
        status = self.index.status("git")
        self.assertEqual(status["tool"]["capabilities"], ["vcs"])
        self.assertEqual(status["tool"]["source"], "declared")

    def test_register_persists_across_instances(self) -> None:
        path = Path(self.tempdir.name) / "capabilities.json"
        CapabilityIndex(path).register("python", path=__file__, version="probe")
        reloaded = CapabilityIndex(path)
        self.assertTrue(reloaded.is_available("python"))
        self.assertEqual(reloaded.status("python")["tool"]["version"], "probe")

    def test_detect_uses_injected_probe_and_records_missing(self) -> None:
        def probe(name: str, spec: dict) -> dict:
            if name == "present":
                return {"name": name, "available": True, "path": "C:/bin/present.exe", "version": "1.0", "reason": "ok"}
            return {"name": name, "available": False, "path": None, "version": "", "reason": "not_found_on_path"}

        results = self.index.detect({"present": {"command": "present"}, "absent": {"command": "absent"}}, probe=probe)
        self.assertTrue(results["present"]["available"])
        self.assertFalse(results["absent"]["available"])
        self.assertTrue(self.index.is_available("present"))
        self.assertFalse(self.index.is_available("absent"))

    def test_require_raises_for_unavailable_tool(self) -> None:
        self.index.register("missing-tool", path="C:/does/not/exist.exe")
        with self.assertRaisesRegex(CapabilityError, "unavailable"):
            self.index.require("missing-tool")
        with self.assertRaisesRegex(CapabilityError, "not registered"):
            self.index.require("never-registered")

    def test_rejects_invalid_scope(self) -> None:
        with self.assertRaisesRegex(CapabilityError, "scope"):
            self.index.register("tool", scope="other")

    def test_schema_is_stable(self) -> None:
        self.assertEqual(CAPABILITY_INDEX_SCHEMA, "cordis.capability-index.v1")


if __name__ == "__main__":
    unittest.main()
