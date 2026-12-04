from __future__ import annotations

import unittest

from ansible_collections.kinglouie.macos.plugins.modules.default_apps import LaunchServices, entry_matches, new_entry, resolve


class DefaultApps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ls = LaunchServices()

    def test_resolve(self):
        self.assertEqual(resolve(self.ls, "mailto:"), ("scheme", "mailto"))
        self.assertEqual(resolve(self.ls, "public.html"), ("type", "public.html"))
        self.assertEqual(resolve(self.ls, "txt"), ("type", "public.plain-text"))
        self.assertEqual(resolve(self.ls, ".txt"), ("type", "public.plain-text"))

    def test_undeclared_extension_uses_tag(self):
        # dyn.* types crash lsd on macOS 27 when used in a handler entry.
        self.assertEqual(resolve(self.ls, "ZZQX"), ("tag", "zzqx"))
        self.assertNotIn("LSHandlerContentType", new_entry("tag", "zzqx", "com.apple.TextEdit"))
        with self.assertRaises(ValueError):
            resolve(self.ls, self.ls.uti_for_extension("zzqx"))
        dyn = {"LSHandlerContentType": self.ls.uti_for_extension("zzqx")}
        self.assertTrue(entry_matches(dyn, "tag", "zzqx", self.ls))
        tag = {"LSHandlerContentTag": "ZZQX", "LSHandlerContentTagClass": "public.filename-extension"}
        self.assertTrue(entry_matches(tag, "tag", "zzqx"))

    def test_handler_and_installed(self):
        self.assertTrue(self.ls.is_installed("com.apple.finder"))
        self.assertFalse(self.ls.is_installed("io.kinglouie.does-not-exist"))
        self.assertIsNotNone(self.ls.handler("scheme", "https"))

    def test_entry_matches(self):
        self.assertTrue(entry_matches({"LSHandlerURLScheme": "mailto"}, "scheme", "mailto"))
        self.assertTrue(entry_matches({"LSHandlerContentType": "Public.HTML"}, "type", "public.html"))
        self.assertFalse(entry_matches({"LSHandlerContentType": "public.html"}, "scheme", "public.html"))
