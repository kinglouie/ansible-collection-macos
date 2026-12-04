from __future__ import annotations

import os
import tempfile
import unittest

from ansible_collections.kinglouie.macos.plugins.modules.dock_items import ItemError, build_tile, describe, signature


class DockItems(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.app = os.path.join(self.tmp, "My App.app")
        self.folder = os.path.join(self.tmp, "Stuff")
        os.mkdir(self.app)
        os.mkdir(self.folder)

    def test_app(self):
        tile, path = build_tile(self.app)
        self.assertEqual(tile["tile-type"], "file-tile")
        self.assertEqual(tile["tile-data"]["file-label"], "My App")
        self.assertTrue(tile["tile-data"]["file-data"]["_CFURLString"].endswith("/My%20App.app/"))
        self.assertEqual(describe(tile), self.app)

    def test_symlink_resolved(self):
        link = os.path.join(self.tmp, "Link.app")
        os.symlink(self.app, link)
        tile, _path = build_tile(link)
        self.assertIn("/My%20App.app/", tile["tile-data"]["file-data"]["_CFURLString"])
        self.assertEqual(tile["tile-data"]["file-label"], "Link")
        # An existing entry with the link path differs, so it is replaced by the resolved path.
        old, _path = build_tile(self.app)
        old["tile-data"]["file-data"]["_CFURLString"] = "file://" + link
        self.assertNotEqual(signature(old), signature(tile))

    def test_spacer(self):
        tile, path = build_tile("small_spacer")
        self.assertEqual(tile["tile-type"], "small-spacer-tile")
        self.assertEqual(describe(tile), "small_spacer")

    def test_missing_path(self):
        self.assertEqual(build_tile(os.path.join(self.tmp, "nope.app")), (None, os.path.join(self.tmp, "nope.app")))

    def test_folder_options(self):
        tile, _path = build_tile({"path": self.folder, "display": "folder", "view": "list", "sort": "kind"})
        self.assertEqual(tile["tile-type"], "directory-tile")
        self.assertEqual((tile["tile-data"]["displayas"], tile["tile-data"]["showas"], tile["tile-data"]["arrangement"]), (1, 3, 5))

    def test_invalid(self):
        for item in ({"path": self.folder, "view": "huge"}, {"path": self.app, "view": "grid"}, {"label": "x"}):
            with self.assertRaises(ItemError):
                build_tile(item)

    def test_signature_ignores_dock_data(self):
        tile, _path = build_tile(self.app)
        stored = {"GUID": 123, "tile-type": "file-tile",
                  "tile-data": dict(tile["tile-data"], book=b"x", **{"file-mod-date": 1})}
        self.assertEqual(signature(stored), signature(tile))

    def test_signature_folder_options(self):
        a, _p = build_tile({"path": self.folder, "view": "grid"})
        b, _p = build_tile({"path": self.folder, "view": "list"})
        self.assertNotEqual(signature(a), signature(b))
