import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FAKE = """#!/usr/bin/env python3
import json, os, sys, uuid
from pathlib import Path

path = Path(os.environ['FAKE_INVENTORY'])
entries = json.loads(path.read_text()) if path.exists() else []
command, *args = sys.argv[2:]
if command == 'create':
    udid = str(uuid.uuid4()).upper()
    entries.append(dict(udid=udid, name=args[0], state='Shutdown', isAvailable=True))
    path.write_text(json.dumps(entries))
    print(udid)
elif command == 'list':
    print(json.dumps({'devices': {'com.apple.CoreSimulator.SimRuntime.iOS-27-0': entries}}))
elif command == '--set' and args[0] == 'testing':
    print('{"devices": {}}')
else:
    sys.exit(2)
"""


class InstallTest(unittest.TestCase):
    def test_install_uses_custom_config_paths_without_override_or_hooks(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            fake = home / "xcrun"
            fake.write_text(FAKE)
            fake.chmod(0o755)
            codex = home / "custom-codex"
            claude = home / "custom-claude"
            codex.mkdir()
            instructions = codex / "AGENTS.md"
            instructions.write_text("Existing Codex preferences.")
            home_agents = home / "AGENTS.md"
            home_agents.write_text("Home directory instructions.\n")
            env = dict(os.environ, HOME=str(home), CODEX_HOME=str(codex),
                       CLAUDE_CONFIG_DIR=str(claude),
                       FAKE_INVENTORY=str(home / "devices"),
                       PATH=f"{home}:{os.environ['PATH']}")
            env.pop("SIM_POOL_HOME", None)

            result = subprocess.run([ROOT / "install-sim-pool"], env=env,
                                    capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"Configured {instructions}", result.stdout)
            self.assertIn(f"Configured {claude / 'CLAUDE.md'}", result.stdout)
            self.assertTrue(instructions.read_text().startswith("Existing Codex preferences.\n\n"))
            for path in (instructions, claude / "CLAUDE.md"):
                text = path.read_text()
                self.assertEqual(text.count("## Local iOS simulator pool"), 1)
                self.assertEqual(text.count("## Temporary iOS simulators"), 1)
                self.assertIn(f"{ROOT / 'sim-pool'} test -scheme <scheme>", text)
            self.assertEqual(home_agents.read_text(), "Home directory instructions.\n")
            self.assertFalse((codex / "AGENTS.override.md").exists())
            self.assertFalse((home / ".codex").exists())
            self.assertFalse((home / ".claude").exists())
            self.assertFalse((codex / "hooks.json").exists())
            self.assertFalse((claude / "settings.json").exists())

    def test_existing_sections_are_preserved_and_only_missing_heading_is_appended(self):
        add_instructions = runpy.run_path(str(ROOT / "install-sim-pool"))["add_instructions"]
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "AGENTS.md"
            existing = "Preferences.\n\n## Local iOS simulator pool\n\nKeep existing rules.\n"
            path.write_text(existing)
            source = ROOT / "sim-pool"

            add_instructions(path, source)
            updated = path.read_text()
            self.assertTrue(updated.startswith(existing))
            self.assertEqual(updated.count("## Local iOS simulator pool"), 1)
            self.assertEqual(updated.count("## Temporary iOS simulators"), 1)
            self.assertNotIn("test -scheme", updated)
            self.assertIn(f"{source} temporary REQUEST_ID", updated)

            add_instructions(path, source)
            self.assertEqual(path.read_text(), updated)

    def test_reinstall_reuses_devices_preserves_instructions_and_link(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            fake = home / "xcrun"
            fake.write_text(FAKE)
            fake.chmod(0o755)
            codex = home / ".codex"
            codex.mkdir()
            override = codex / "AGENTS.override.md"
            override.write_text("Existing preferences.\n")
            claude_home = home / ".claude"
            claude_home.mkdir()
            settings = claude_home / "settings.json"
            settings.write_text('{"hooks":{"PreToolUse":[{"matcher":"Edit","hooks":[]}]}}')
            env = dict(os.environ, HOME=str(home), CODEX_HOME=str(codex),
                       CLAUDE_CONFIG_DIR=str(home / ".claude"),
                       FAKE_INVENTORY=str(home / "devices"),
                       PATH=f"{home}:{os.environ['PATH']}")
            env.pop("SIM_POOL_HOME", None)

            installer = ROOT / "install-sim-pool"
            self.assertTrue(installer.is_file(), "Repository installer is missing")
            duo = "58039C64-5C2E-4D1D-848A-417DFBC183A3"
            for attempt in range(3):
                if attempt == 1:
                    config = json.loads(settings.read_text())
                    config["hooks"]["PreToolUse"][1]["hooks"][0]["command"] += f" --interactive-device={duo}"
                    settings.write_text(json.dumps(config))
                result = subprocess.run([installer, "--hooks"], env=env, capture_output=True,
                                        text=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Sim Pool A", result.stdout)
            inventory = (home / "devices").read_text()
            self.assertEqual(inventory.count('"udid"'), 2)
            self.assertTrue(override.read_text().startswith("Existing preferences.\n"))
            self.assertFalse((codex / "AGENTS.md").exists())
            self.assertEqual(override.read_text().count("## Local iOS simulator pool"), 1)
            claude = (home / ".claude/CLAUDE.md").read_text()
            self.assertEqual(claude.count("## Local iOS simulator pool"), 1)
            self.assertIn("current task holds its reservation", claude)
            for instructions in (override.read_text(), claude):
                self.assertEqual(instructions.count("## Temporary iOS simulators"), 1)
                self.assertIn("do not approve on their behalf", instructions)
                self.assertIn("temporary REQUEST_ID", instructions)
            self.assertEqual((home / ".local/bin/sim-pool").resolve(), ROOT / "sim-pool")
            codex_hooks = json.loads((codex / "hooks.json").read_text())["hooks"]["PreToolUse"]
            claude_hooks = json.loads(settings.read_text())["hooks"]["PreToolUse"]
            self.assertEqual(len(codex_hooks), 1)
            self.assertEqual(len(claude_hooks), 2)
            self.assertEqual(claude_hooks[0]["matcher"], "Edit")
            self.assertNotIn(duo, claude_hooks[1]["hooks"][0]["command"])
            self.assertNotIn(duo, codex_hooks[0]["hooks"][0]["command"])
