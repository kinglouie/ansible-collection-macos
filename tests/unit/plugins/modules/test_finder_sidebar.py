from __future__ import annotations

import plistlib
import unittest

from ansible_collections.kinglouie.macos.plugins.modules.finder_sidebar import (
    IS_HOME,
    SPECIAL,
    NSDate,
    SidebarError,
    archive,
    build_items,
    display,
    home_item,
    unarchive,
    wanted_paths,
)

HOME = "/Users/me"


class Archive(unittest.TestCase):
    def test_roundtrip(self):
        root = {
            "items": [
                {"visibility": 0, "CustomItemProperties": {SPECIAL: IS_HOME}, "Bookmark": b"book\x00", "uuid": "A"},
                {"visibility": 1, "CustomItemProperties": {"seen": NSDate(818267745.5)}, "Bookmark": b"x", "uuid": "B"},
            ],
            "properties": {"com.apple.LSSharedFileList.ForceTemplateIcons": True},
        }
        self.assertEqual(unarchive(archive(root)), root)

    def test_keyed_archive_layout(self):
        doc = plistlib.loads(archive({"items": [], "properties": {}}))
        self.assertEqual(doc["$archiver"], "NSKeyedArchiver")
        self.assertEqual(doc["$objects"][0], "$null")
        names = {o["$classname"] for o in doc["$objects"] if isinstance(o, dict) and "$classname" in o}
        self.assertEqual(names, {"NSDictionary", "NSArray"})

    def test_shared_objects(self):
        # Finder shares equal values (e.g. one 0 for all visibilities); decoding resolves each reference.
        doc = {
            "$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": plistlib.UID(1)},
            "$objects": ["$null",
                         {"NS.objects": [plistlib.UID(3), plistlib.UID(3)], "$class": plistlib.UID(2)},
                         {"$classname": "NSMutableArray", "$classes": ["NSMutableArray", "NSArray", "NSObject"]},
                         0],
        }
        self.assertEqual(unarchive(plistlib.dumps(doc, fmt=plistlib.FMT_BINARY)), [0, 0])

    def test_unknown_class(self):
        doc = {
            "$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": plistlib.UID(1)},
            "$objects": ["$null", {"$class": plistlib.UID(2)}, {"$classname": "NSURL", "$classes": ["NSURL"]}],
        }
        with self.assertRaises(SidebarError):
            unarchive(plistlib.dumps(doc, fmt=plistlib.FMT_BINARY))


class Planning(unittest.TestCase):
    def test_wanted_paths(self):
        paths, missing = wanted_paths(["/a", "/nope", "/a", "/b/"], exists=lambda p: p != "/nope")
        self.assertEqual(paths, ["/a", "/b"])
        self.assertEqual(missing, ["/nope"])

    def test_build_items_reuses_existing(self):
        old = {"visibility": 0, "CustomItemProperties": {}, "Bookmark": b"finder", "uuid": "OLD"}
        items = build_items([HOME + "/dev", HOME], [(HOME + "/dev", old), (HOME + "/Documents", {})], HOME,
                            new_bookmark=lambda p: ("new:" + p).encode(), new_uuid=lambda: "NEW")
        self.assertIs(items[0], old)
        self.assertEqual(items[1]["Bookmark"], b"new:/Users/me")
        self.assertEqual(items[1]["CustomItemProperties"], {SPECIAL: IS_HOME})
        self.assertEqual(items[1]["uuid"], "NEW")
        self.assertEqual(len(items), 2)

    def test_home_item(self):
        home = {"visibility": 0, "CustomItemProperties": {SPECIAL: IS_HOME}}
        volumes = {"items": [{"CustomItemProperties": {SPECIAL: "com.apple.LSSharedFileList.IsTrash"}}, home]}
        self.assertIs(home_item(volumes), home)
        self.assertIsNone(home_item(None))
        self.assertIsNone(home_item({"items": []}))

    def test_display(self):
        self.assertEqual(display(HOME, HOME), "~")
        self.assertEqual(display(HOME + "/dev", HOME), "~/dev")
        self.assertEqual(display("/Users/meier", HOME), "/Users/meier")
        self.assertEqual(display("/Applications", HOME), "/Applications")


if __name__ == "__main__":
    unittest.main()
