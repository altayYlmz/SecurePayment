"""HW4: leaked-secret exploit and regression check.

A real credential (the acquirer settlement API key) was committed to the
repository in config.py. These tests assert the SAFE state -- no provider secret
in the tracked source, and the key resolved from the environment -- so they FAIL
on hw4-vulnerable and PASS on hw4-fixed. The CI pipeline (gitleaks, and the
Semgrep secret rules) catches the same leak independently.
"""
import importlib
import os
import re
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import config

ROOT = Path(__file__).resolve().parents[2]
# Provider-style secret tokens (the gitleaks "stripe" rule family). Kept as a
# split pattern so this scanner file does not itself contain a matching token.
SECRET = re.compile("sk_" + r"(?:live|test)_[A-Za-z0-9]{16,}")
CODE = (".py", ".js", ".mjs", ".html", ".css", ".yml", ".yaml", ".json", ".txt",
        ".env", ".cfg", ".ini")
SELF = "tests/security/hw4_secret_scan.py"


def tracked_files():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT,
                         capture_output=True, text=True, check=True)
    return [line for line in out.stdout.splitlines() if line]


class SecretLeakTest(unittest.TestCase):
    def test_no_provider_secret_in_tracked_source(self):
        leaks = []
        for rel in tracked_files():
            # The scanner and the write-up quote the pattern on purpose.
            if rel == SELF or rel.startswith("docs/") or not rel.endswith(CODE):
                continue
            text = (ROOT / rel).read_text(encoding="utf-8", errors="ignore")
            if SECRET.search(text):
                leaks.append(rel)
        self.assertEqual(leaks, [], f"Secret-like tokens found in tracked files: {leaks}")

    def test_config_has_no_hardcoded_credential(self):
        source = (ROOT / "config.py").read_text(encoding="utf-8")
        self.assertNotRegex(source, SECRET)
        # The key must be sourced from the environment, not a literal.
        self.assertIn("environ", source)

    def test_acquirer_key_resolves_from_environment(self):
        token = "ACQ-TEST-ENV-" + "x" * 20
        with mock.patch.dict(os.environ, {"ACQUIRER_API_KEY": token}):
            reloaded = importlib.reload(config)
            try:
                self.assertEqual(reloaded.ACQUIRER_API_KEY, token)
            finally:
                importlib.reload(config)


if __name__ == "__main__":
    unittest.main()
