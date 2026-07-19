from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cordis_bridge.setup import (
    BEGIN_MARKER,
    PROTOCOL_BEGIN,
    SetupError,
    setup_claude_code,
    setup_codex,
    setup_hermes,
    setup_opencode,
)


class CordisCodexSetupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.config = Path(self.tempdir.name) / "config.toml"

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_setup_adds_managed_block_and_preserves_existing_config(self) -> None:
        self.config.write_text('model = "example"\n', encoding="utf-8")
        with patch("cordis_bridge.setup.sys.executable", r"C:\Cordis\python.exe"):
            result = setup_codex(self.config, Path(self.tempdir.name) / "state")
        content = self.config.read_text(encoding="utf-8")
        self.assertIn('model = "example"', content)
        self.assertIn(BEGIN_MARKER, content)
        self.assertIn('[mcp_servers.cordis]', content)
        self.assertIn('command = "C:\\\\Cordis\\\\python.exe"', content)
        self.assertTrue(result["changed"])
        self.assertTrue(Path(result["backup_path"]).is_file())

    def test_setup_is_idempotent(self) -> None:
        first = setup_codex(self.config)
        second = setup_codex(self.config)
        self.assertTrue(first["changed"])
        self.assertFalse(second["changed"])
        self.assertEqual(self.config.read_text(encoding="utf-8").count(BEGIN_MARKER), 1)

    def test_setup_refuses_unmanaged_existing_server(self) -> None:
        self.config.write_text("[mcp_servers.cordis]\ncommand = 'custom'\n", encoding="utf-8")
        with self.assertRaises(SetupError):
            setup_codex(self.config)

    @patch("cordis_bridge.setup._protocol_path")
    def test_setup_installs_managed_usage_protocol(self, protocol_path) -> None:
        protocol = Path(self.tempdir.name) / "AGENTS.md"
        protocol_path.return_value = protocol
        setup_codex(self.config, Path(self.tempdir.name) / "state")
        first = protocol.read_text(encoding="utf-8")
        self.assertIn(PROTOCOL_BEGIN, first)
        self.assertIn("cordis_begin", first)
        setup_codex(self.config, Path(self.tempdir.name) / "state")
        self.assertEqual(protocol.read_text(encoding="utf-8").count(PROTOCOL_BEGIN), 1)

    def test_opencode_setup_merges_official_local_mcp_schema(self) -> None:
        self.config.write_text('{"model": "example"}\n', encoding="utf-8")
        state = Path(self.tempdir.name) / "opencode-state"
        with patch("cordis_bridge.setup._protocol_path", return_value=Path(self.tempdir.name) / "AGENTS.md"):
            result = setup_opencode(self.config, state)
        value = __import__("json").loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual(value["model"], "example")
        self.assertEqual(value["mcp"]["cordis"]["type"], "local")
        self.assertEqual(value["mcp"]["cordis"]["command"][-1], str(state.resolve()))
        self.assertTrue(value["mcp"]["cordis"]["enabled"])
        self.assertTrue(result["changed"])

    @patch("cordis_bridge.setup._host_executable", return_value="claude")
    @patch("cordis_bridge.setup._run")
    def test_claude_setup_uses_official_user_scope_cli(self, run, _host) -> None:
        from subprocess import CompletedProcess

        run.side_effect = [
            CompletedProcess([], 1, "", "not found"),
            CompletedProcess([], 0, "added", ""),
            CompletedProcess([], 0, "connected", ""),
        ]
        with patch("cordis_bridge.setup._protocol_path", return_value=Path(self.tempdir.name) / "CLAUDE.md"):
            result = setup_claude_code(Path(self.tempdir.name) / "claude-state")
        add = run.call_args_list[1].args[0]
        self.assertEqual(add[:6], ["claude", "mcp", "add", "--scope", "user", "cordis"])
        self.assertTrue(result["verified"])

    @patch("cordis_bridge.setup._host_executable", return_value="hermes")
    @patch("cordis_bridge.setup._run")
    def test_hermes_setup_confirms_tools_and_verifies_connection(self, run, _host) -> None:
        from subprocess import CompletedProcess

        run.side_effect = [
            CompletedProcess([], 1, "missing", ""),
            CompletedProcess([], 0, "Saved 'cordis'", ""),
            CompletedProcess([], 0, "Connected", ""),
        ]
        with patch("cordis_bridge.setup._protocol_path", return_value=Path(self.tempdir.name) / "AGENTS.md"):
            result = setup_hermes(Path(self.tempdir.name) / "hermes-state")
        self.assertEqual(run.call_args_list[1].kwargs["input_text"], "y\n")
        self.assertTrue(result["verified"])
