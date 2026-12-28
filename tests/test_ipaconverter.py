"""Run with: python -m unittest discover tests"""

import io
import os
import plistlib
import stat
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import ipaconverter as ipa  # noqa: E402

MACHO = b"\xcf\xfa\xed\xfe" + b"\0" * 5000
INFO = {
    "CFBundleDisplayName": "Demo Notes",
    "CFBundleExecutable": "Demo",
    "CFBundleIdentifier": "com.example.demonotes",
    "CFBundleShortVersionString": "2.4.1",
    "CFBundleVersion": "37",
    "MinimumOSVersion": "15.0",
}
FILES = {
    "Info.plist": (plistlib.dumps(INFO, fmt=plistlib.FMT_BINARY), 0o644),
    "Demo": (MACHO, 0o755),
    "run.sh": (b"#!/bin/sh\n", 0o755),
    "Assets.car": (b"assets" * 100, 0o644),
    "Frameworks/Core.framework/Core": (MACHO, 0o755),
    "Watch/Mini.app/Info.plist": (b"nested", 0o644),
    "fr.lproj/Été.strings": (b"x", 0o644),
}


class ConvertTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def path(self, *parts):
        return os.path.join(self.dir, *parts)

    def make_zip(self, files=FILES, root="build/Demo.app/", extra=(), unix=True):
        path = self.path("input.zip")
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, (data, mode) in files.items():
                self.add(zf, root + name, data, stat.S_IFREG | mode if unix else 0)
            for name, data, mode in extra:
                self.add(zf, name, data, mode)
        return path

    @staticmethod
    def add(zf, name, data, mode):
        zi = zipfile.ZipInfo(name, (2024, 5, 6, 7, 8, 10))
        zi.create_system = 3 if mode else 0
        zi.external_attr = mode << 16
        zf.writestr(zi, data)

    def make_folder(self):
        for name, (data, _mode) in FILES.items():
            path = self.path("Demo.app", *name.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(data)
        return self.path("Demo.app")

    def read(self, ipa_path):
        with zipfile.ZipFile(ipa_path) as zf:
            self.assertIsNone(zf.testzip())
            names = zf.namelist()
            self.assertEqual(len(names), len(set(names)))
            self.assertTrue(all(zi.create_system == 3 for zi in zf.infolist()))
            return {zi.filename: (zf.read(zi), zi.external_attr >> 16) for zi in zf.infolist()}

    def fails(self, path, message, **kwargs):
        with self.assertRaisesRegex(ipa.ConverterError, message):
            ipa.generate(path, **kwargs)
        self.assertEqual([f for f in os.listdir(self.dir) if f.endswith((".ipa", ".tmp"))], [])

    def test_zip(self):
        result = ipa.generate(self.make_zip())
        self.assertEqual(result.output, self.path("Demo.ipa"))
        self.assertEqual(
            (result.name, result.version, result.bundle_id, result.minimum_ios),
            ("Demo Notes", "2.4.1 (37)", "com.example.demonotes", "15.0"),
        )
        out = self.read(result.output)
        for name, (data, mode) in FILES.items():
            self.assertEqual(out["Payload/Demo.app/" + name], (data, stat.S_IFREG | mode), name)
        self.assertEqual(out["Payload/Demo.app/"][1], 0o040755)
        self.assertIn("Payload/Demo.app/Frameworks/Core.framework/", out)
        self.assertTrue(all(name.startswith("Payload/") for name in out))

    def test_zip_without_unix_permissions(self):
        out = self.read(ipa.generate(self.make_zip(unix=False)).output)
        self.assertEqual(out["Payload/Demo.app/Demo"][1], 0o100755)
        self.assertEqual(out["Payload/Demo.app/Frameworks/Core.framework/Core"][1], 0o100755)
        self.assertEqual(out["Payload/Demo.app/Assets.car"][1], 0o100644)

    def test_folder(self):
        app = self.make_folder()
        for source in (app, app + os.sep):
            out = self.read(ipa.generate(source).output)
            self.assertEqual(out["Payload/Demo.app/Demo"], (MACHO, 0o100755))
            self.assertEqual(out["Payload/Demo.app/Assets.car"][1], 0o100644)

    def test_parent_folder(self):
        self.make_folder()
        result = ipa.generate(self.dir, self.path("out", ""))
        self.assertEqual(result.output, self.path("out", "Demo.ipa"))

    def test_symlink_is_kept(self):
        extra = [("build/Demo.app/Alias", b"Demo", 0o120777)]
        out = self.read(ipa.generate(self.make_zip(extra=extra)).output)
        self.assertEqual(out["Payload/Demo.app/Alias"], (b"Demo", 0o120777))

    def test_junk_and_unsafe_names_are_left_out(self):
        extra = [
            (name, b"no", 0o100644)
            for name in (
                "__MACOSX/._Demo.app", "__MACOSX/Fake.app/x", "build/Demo.app/.DS_Store",
                "../evil.txt", "build/Demo.app/../../../evil.txt", "/evil.txt", "C:/evil.txt",
            )
        ]
        out = self.read(ipa.generate(self.make_zip(extra=extra)).output)
        self.assertFalse([n for n in out if "evil" in n or "MACOSX" in n or "DS_Store" in n])

    def test_overwrite(self):
        source = self.make_zip()
        ipa.generate(source)
        with self.assertRaises(ipa.OutputExistsError):
            ipa.generate(source, overwrite=False)
        ipa.generate(source)

    def test_failure_keeps_the_old_ipa(self):
        source = self.make_zip()
        output = ipa.generate(source).output
        before = self.read(output)
        with open(source, "r+b") as fh:
            data = fh.read()
            at = data.index(b"Assets.car") + 20
            fh.seek(at)
            fh.write(b"\xff" * 20)
        with self.assertRaisesRegex(ipa.ConverterError, "damaged"):
            ipa.generate(source)
        self.assertEqual(self.read(output), before)
        self.assertFalse([f for f in os.listdir(self.dir) if f.endswith(".tmp")])

    def test_simulator_build_warns(self):
        info = plistlib.dumps({**INFO, "CFBundleSupportedPlatforms": ["iPhoneSimulator"]})
        result = ipa.generate(self.make_zip({**FILES, "Info.plist": (info, 0o644)}))
        self.assertIn("Simulator", result.warnings[0])

    def test_bad_input(self):
        self.fails(self.path("missing.zip"), "not found")
        no_plist = {k: v for k, v in FILES.items() if k != "Info.plist"}
        self.fails(self.make_zip(no_plist), "no Info.plist")
        self.fails(self.make_zip({**FILES, "Info.plist": (b"garbage", 0o644)}), "damaged")
        self.fails(self.make_zip({"a.txt": (b"x", 0o644)}, root="stuff/"), "no .app")
        extra = [("build/Other.app/Info.plist", b"x", 0o100644)]
        self.fails(self.make_zip(extra=extra), "several .app")
        with open(self.path("text.zip"), "wb") as fh:
            fh.write(b"hello")
        self.fails(self.path("text.zip"), "not a valid zip")

    def test_read_ipa(self):
        made = ipa.generate(self.make_zip())
        read = ipa.read_ipa(made.output)
        for name in ("name", "version", "bundle_id", "output", "files", "execs", "bytes"):
            self.assertEqual(getattr(read, name), getattr(made, name), name)
        with self.assertRaisesRegex(ipa.ConverterError, "not a valid .ipa"):
            ipa.read_ipa(__file__)

    def test_password_protected_zip(self):
        path = self.make_zip()
        with open(path, "rb") as fh:
            data = bytearray(fh.read())
        for signature, flags in ((b"PK\x01\x02", 8), (b"PK\x03\x04", 6)):
            at = data.find(signature)
            while at >= 0:
                data[at + flags] |= 1
                at = data.find(signature, at + 4)
        with open(path, "wb") as fh:
            fh.write(data)
        self.fails(path, "password")

    def test_output_inside_the_app(self):
        app = self.make_folder()
        self.fails(app, "inside the .app", output=app)

    def test_command_line(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(ipa.main([self.make_zip(), "-o", self.path("My App")]), 0)
            self.assertEqual(ipa.main([self.path("missing.zip")]), 1)
        self.assertTrue(os.path.isfile(self.path("My App.ipa")))
        self.assertIn("Demo Notes 2.4.1 (37)", out.getvalue())
        self.assertIn("not found", err.getvalue())


if __name__ == "__main__":
    unittest.main()
