"""Checks the link between the window and its helper, without Apple or an iPhone."""

import os
import re
import sys
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

import iphone_install  # noqa: E402

ECHO = """
import json, os, sys, tempfile
request = json.loads(sys.stdin.readline())
open(os.path.join(tempfile.gettempdir(), "unpacked"), "w").close()
print("not json")
print(json.dumps({"event": "status", "text": request["password"], "temp": tempfile.gettempdir()}))
if request["finish"]:
    print(json.dumps({"event": "done"}))
"""


class HelperTest(unittest.TestCase):
    def run_helper(self, **request):
        popen = iphone_install.subprocess.Popen

        def fake(args, **kwargs):
            return popen([sys.executable, "-c", ECHO], **kwargs)

        with mock.patch.object(iphone_install.subprocess, "Popen", fake):
            helper = iphone_install.Helper("helper", "install")
        self.addCleanup(helper._process.stdin.close)
        self.addCleanup(helper._process.stdout.close)
        helper.send(request)
        return [helper.events.get(timeout=20), helper.events.get(timeout=20)]

    def test_messages(self):
        first, last = self.run_helper(password='pä"ss\\', finish=True)
        self.assertEqual(first["text"], 'pä"ss\\')
        self.assertEqual(last, {"event": "done"})

    def test_early_stop_is_an_error_and_cleans_up(self):
        first, last = self.run_helper(password="x", finish=False)
        self.assertEqual(last["event"], "error")
        self.assertFalse(os.path.exists(first["temp"]))

    def test_every_error_kind_has_advice(self):
        with open(os.path.join(ROOT, "installer-helper", "src", "main.rs"), encoding="utf-8") as fh:
            source = fh.read().split("fn explain")[1].split("#[tokio::main]")[0]
        kinds = set(re.findall(r'(?:=> |, )"([a-z_]+)"', source)) | {"max_apps"}
        self.assertEqual(kinds - {"other", "cancelled"}, set(iphone_install.ADVICE))


if __name__ == "__main__":
    unittest.main()
