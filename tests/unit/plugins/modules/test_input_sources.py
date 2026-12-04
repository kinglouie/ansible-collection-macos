from __future__ import annotations

import unittest

from ansible_collections.kinglouie.macos.plugins.modules.input_sources import TextInputSources, find, is_enabled

EURKEY_OLD = dict(id="de.example.EurKEY-Next.keylayout.EurKEYNext", name="EurKEY Next", enabled=False, ref=1)
EURKEY_ON = dict(id="de.example.EurKEY-Next.eurkeynext", name="EurKEY Next", enabled=True, ref=2)
ABC = dict(id="com.apple.keylayout.ABC", name="ABC", enabled=False, ref=3)


class Matching(unittest.TestCase):
    def test_find_by_id_or_name(self):
        self.assertIs(find([ABC], "com.apple.keylayout.abc"), ABC)
        self.assertIs(find([ABC], "ABC"), ABC)
        self.assertIsNone(find([ABC], "German"))

    def test_enabled_source_first(self):
        self.assertIs(find([EURKEY_OLD, EURKEY_ON], "EurKEY Next"), EURKEY_ON)

    def test_enabled_under_other_identifier(self):
        # Enabling a layout may enable it under another identifier with the same name.
        self.assertTrue(is_enabled([EURKEY_OLD, EURKEY_ON], "EurKEY Next"))
        self.assertFalse(is_enabled([EURKEY_OLD], "EurKEY Next"))


class System(unittest.TestCase):
    def test_lists_keyboard_sources(self):
        tis = TextInputSources()
        sources = tis.sources()
        self.assertTrue(any(s["id"] == "com.apple.keylayout.ABC" for s in sources))
        self.assertTrue(tis.current()["id"])
