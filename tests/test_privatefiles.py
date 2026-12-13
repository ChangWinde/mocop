from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mocop import privatefiles
from mocop.lifecycle import (
    UserServiceManager,
    ensure_access_token,
    initialize_config,
    read_access_token,
)
from mocop.migration import migrate_config

ROOT = Path(__file__).resolve().parents[1]
# The process dies where the bytes would become durable: whatever the final
# path shows then is what a crash leaves behind.
CRASH_AT_FSYNC = """
import os, sys
from pathlib import Path
os.fsync = lambda _descriptor: os._exit(9)
root = Path(sys.argv[1])
"""


class PrivateFileTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def crash(self, script: str) -> None:
        completed = subprocess.run(
            [sys.executable, "-c", CRASH_AT_FSYNC + script, str(self.root)],
            env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(completed.returncode, 9, completed.stderr)

    def test_crash_mid_write_never_blocks_the_next_run(self) -> None:
        config = self.root / "config.json"
        self.crash(
            "from mocop.lifecycle import initialize_config\n"
            "initialize_config(root / 'config.json', ('gpu-01',))\n"
        )
        self.assertFalse(config.exists())
        initialize_config(config, ("gpu-01",))

        self.crash(
            "from mocop.lifecycle import ensure_access_token\n"
            "ensure_access_token(root / 'config.json')\n"
        )
        self.assertFalse((self.root / "access-token").exists())
        self.assertGreaterEqual(len(read_access_token(ensure_access_token(config))), 32)

        target = self.root / "new" / "config.json"
        self.crash(
            "from mocop.migration import migrate_config\n"
            "migrate_config(root / 'config.json', root / 'new' / 'config.json', current_hostname='new-monitor')\n"
        )
        self.assertFalse(target.exists())
        migrate_config(config, target, current_hostname="new-monitor")
        self.assertEqual(json.loads(target.read_text("utf-8"))["hosts"], ["gpu-01"])

    def test_crash_mid_write_keeps_the_previous_file(self) -> None:
        config = self.root / "config.json"
        initialize_config(config, ("gpu-01",))
        before = config.read_bytes()
        self.crash(
            "from mocop.discovery import OpenSshConfigHostSource\n"
            "from mocop.inventory import ConfigInventory\n"
            "ConfigInventory(root / 'config.json', OpenSshConfigHostSource(),\n"
            "    lambda _config: None).update_host_group('gpu-01', 'training')\n"
        )
        self.assertEqual(config.read_bytes(), before)

        unit = self.root / "units" / "mocop.service"
        unit.parent.mkdir(mode=0o700)
        unit.write_text("[Unit]\nDescription=previous\n", encoding="utf-8")
        self.crash(
            "from mocop.lifecycle import UserServiceManager, ensure_access_token\n"
            "import mocop.lifecycle as lifecycle\n"
            "lifecycle.ensure_access_token = lambda path: path\n"
            "UserServiceManager(config_path=root / 'config.json',\n"
            "    unit_path=root / 'units' / 'mocop.service',\n"
            "    python_executable=Path(sys.executable), run=lambda _: 0).install()\n"
        )
        self.assertIn("previous", unit.read_text(encoding="utf-8"))

    def test_publishes_the_whole_file_with_its_mode(self) -> None:
        path = self.root / "state"
        privatefiles.write_private_file(path, b"first")
        self.assertEqual(path.read_bytes(), b"first")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

        privatefiles.write_private_file(path, b"second", mode=0o644)
        self.assertEqual(path.read_bytes(), b"second")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
        self.assertEqual(os.listdir(self.root), ["state"])

    def test_exclusive_never_replaces_an_existing_name(self) -> None:
        path = self.root / "state"
        path.write_bytes(b"theirs")
        dangling = self.root / "dangling"
        dangling.symlink_to(self.root / "nowhere")
        for existing in (path, dangling):
            with (
                self.subTest(existing=existing.name),
                self.assertRaises(FileExistsError),
            ):
                privatefiles.write_private_file(existing, b"ours", exclusive=True)
        self.assertEqual(path.read_bytes(), b"theirs")
        self.assertTrue(dangling.is_symlink())
        self.assertEqual(sorted(os.listdir(self.root)), ["dangling", "state"])

    def test_failure_before_publication_leaves_no_trace(self) -> None:
        path = self.root / "state"
        path.write_bytes(b"previous")
        for failing in ("fsync", "replace"):
            with (
                self.subTest(failing=failing),
                patch(f"mocop.privatefiles.os.{failing}", side_effect=OSError("full")),
                self.assertRaises(OSError),
            ):
                privatefiles.write_private_file(path, b"next")
            self.assertEqual(path.read_bytes(), b"previous")
            self.assertEqual(os.listdir(self.root), ["state"])

    def test_failed_rollback_releases_the_lifecycle_lock(self) -> None:
        # The unit rewrite raised an error type the rollback did not catch, so
        # the lock stayed held and every later install or uninstall waited.
        config = self.root / "config.json"
        initialize_config(config, ("gpu-01",))
        unit = self.root / "units" / "mocop.service"
        unit.parent.mkdir(mode=0o700)
        unit.write_text("[Unit]\nDescription=previous\n", encoding="utf-8")
        manager = UserServiceManager(
            config_path=config,
            unit_path=unit,
            python_executable=Path(sys.executable),
            run=lambda arguments: int("restart" in arguments),
        )
        real_replace = os.replace
        calls = []

        def fail_on_rollback(source: str, target: str) -> None:
            calls.append(target)
            if len(calls) > 1:
                raise OSError("read only")
            real_replace(source, target)

        with (
            patch("mocop.lifecycle.os.replace", side_effect=fail_on_rollback),
            self.assertRaisesRegex(Exception, "rollback"),
        ):
            manager.install()
        self.assertIsNone(manager._lifecycle_lock_fd)


if __name__ == "__main__":
    unittest.main()
