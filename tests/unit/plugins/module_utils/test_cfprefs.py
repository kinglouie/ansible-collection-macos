"""Tests against the real CFPreferences API, using a throw-away plist file in a temp directory.

Only run on macOS. Does not touch real preference domains.
"""
from __future__ import annotations

import datetime
import os
import plistlib
import shutil
import sys
import tempfile
import unittest

from ansible_collections.kinglouie.macos.plugins.module_utils.cfprefs import (
    CFPrefsError,
    Preferences,
    cf_to_python,
    python_to_cf,
    resolve_domain,
)


@unittest.skipUnless(sys.platform == "darwin", "macOS only")
class RoundTrip(unittest.TestCase):
    def test_all_types(self):
        value = {
            "s": "hällo",
            "i": 42,
            "f": 0.25,
            "t": True,
            "n": False,
            "d": datetime.datetime(2026, 12, 4, 10, 0, 0),
            "b": b"\x00\x01",
            "a": [1, "x", {"deep": [True]}],
        }
        with python_to_cf(value) as ref:
            self.assertEqual(cf_to_python(ref), value)

    def test_null(self):
        self.assertIsNone(cf_to_python(None))

    def test_unstorable(self):
        with self.assertRaises(CFPrefsError):
            python_to_cf({"a": None})


@unittest.skipUnless(sys.platform == "darwin", "macOS only")
class PathDomain(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="cfprefs-test-")
        self.domain = os.path.join(self.dir, "io.kinglouie.test.plist")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _file(self):
        with open(self.domain, "rb") as fh:
            return plistlib.load(fh)

    def test_write_read_delete(self):
        p = Preferences(self.domain)
        self.assertIsNone(p.read("missing"))
        p.write("k", {"nested": [1, 2]})
        p.write("flag", False)
        self.assertEqual(p.read("k"), {"nested": [1, 2]})
        self.assertIs(p.read("flag"), False)
        self.assertEqual(self._file(), {"k": {"nested": [1, 2]}, "flag": False})
        self.assertEqual(p.read_all(), {"k": {"nested": [1, 2]}, "flag": False})
        p.write("k", None)
        self.assertIsNone(p.read("k"))
        self.assertEqual(self._file(), {"flag": False})


class Resolve(unittest.TestCase):
    def test_global(self):
        self.assertIsNone(resolve_domain("NSGlobalDomain"))
        self.assertIsNone(resolve_domain("-g"))

    def test_path(self):
        self.assertEqual(resolve_domain("/tmp/x.plist"), "/tmp/x")
        self.assertEqual(resolve_domain("~/x"), os.path.expanduser("~/x"))

    def test_sandboxed_app_detection(self):
        from ansible_collections.kinglouie.macos.plugins.module_utils.cfprefs import is_sandboxed_app
        self.assertTrue(is_sandboxed_app("com.apple.TextEdit"))
        self.assertFalse(is_sandboxed_app("com.apple.Terminal"))
        self.assertFalse(is_sandboxed_app("io.kinglouie.does-not-exist"))

    def test_plain(self):
        self.assertEqual(resolve_domain("io.kinglouie.does-not-exist"), "io.kinglouie.does-not-exist")

    def test_container_only_for_current_user_any_host(self):
        home = tempfile.mkdtemp(prefix="cfprefs-home-")
        try:
            cdir = os.path.join(home, "Library/Containers/io.kinglouie.app/Data/Library/Preferences")
            os.makedirs(cdir)
            old = os.environ.get("HOME")
            os.environ["HOME"] = home
            try:
                self.assertEqual(resolve_domain("io.kinglouie.app"), os.path.join(cdir, "io.kinglouie.app"))
                self.assertEqual(resolve_domain("io.kinglouie.app", host="currentHost"), "io.kinglouie.app")
                self.assertEqual(resolve_domain("io.kinglouie.app", user="anyUser"), "io.kinglouie.app")
                self.assertEqual(resolve_domain("io.kinglouie.app", container="never"), "io.kinglouie.app")
            finally:
                if old is None:
                    del os.environ["HOME"]
                else:
                    os.environ["HOME"] = old
        finally:
            shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
