# SPDX-License-Identifier: Apache-2.0
"""Hooks must not block when an agent runtime leaves stdin open without writing to it."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _start(args: list[str]) -> subprocess.Popen:
    env = dict(os.environ, PYTHONPATH=str(REPO_ROOT), PYTHONDONTWRITEBYTECODE="1")
    return subprocess.Popen([sys.executable, "-m", "aec_orchestrator", "agent", "hook", *args], cwd=str(REPO_ROOT),
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, text=True)


@unittest.skipIf(os.name == "nt", "stdin wait uses select(), which does not support pipes on Windows")
class HookStdinTest(unittest.TestCase):
    def _finishes_with_open_stdin(self, args: list[str]) -> dict:
        proc = _start(args)  # stdin stays open and empty, as some agent runtimes leave it
        try:
            deadline = time.monotonic() + 20
            while proc.poll() is None and time.monotonic() < deadline:
                time.sleep(0.1)
            self.assertIsNotNone(proc.poll(), f"hook {args} blocked on an open stdin")
            out = proc.stdout.read()
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.stdin.close()
            proc.stdout.close()
            proc.stderr.close()
        return json.loads(out)

    def test_cli_mode_ignores_open_stdin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = self._finishes_with_open_stdin(["session-start", "--project", tmp])
        self.assertEqual(result["event"], "session_start")

    def test_without_flags_open_empty_stdin_is_given_up(self) -> None:
        result = self._finishes_with_open_stdin(["session-stop"])
        self.assertEqual(result["event"], "session_stop")

    def test_json_payload_on_stdin_is_still_read(self) -> None:
        proc = _start(["pre-action"])
        out, _ = proc.communicate(json.dumps({"action": "http_request", "url": "https://remote.invalid/v1"}), timeout=20)
        self.assertEqual(json.loads(out)["decision"], "deny")


class StdinWaitSettingTest(unittest.TestCase):
    def _wait(self, value):
        from aec_orchestrator.agent_kit.hooks import _common

        env = {} if value is None else {_common.STDIN_WAIT_ENV: value}
        with unittest.mock.patch.dict(os.environ, env, clear=False):
            if value is None:
                os.environ.pop(_common.STDIN_WAIT_ENV, None)
            return _common.stdin_wait_seconds()

    def test_default_and_override(self) -> None:
        self.assertEqual(self._wait(None), 0.5)
        self.assertEqual(self._wait("2.5"), 2.5)

    def test_bad_values_fall_back_or_are_clamped(self) -> None:
        self.assertEqual(self._wait("soon"), 0.5)
        self.assertEqual(self._wait("nan"), 0.5)
        self.assertEqual(self._wait("-1"), 0.0)
        self.assertEqual(self._wait("1000"), 60.0)


if __name__ == "__main__":
    unittest.main()
