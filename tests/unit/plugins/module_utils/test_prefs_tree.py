from __future__ import annotations

import datetime
import unittest

from ansible_collections.kinglouie.macos.plugins.module_utils.prefs_tree import (
    diff_lines,
    MISSING,
    TreeError,
    cast,
    check_storable,
    deep_merge,
    delete_in,
    get_in,
    set_in,
    split_key,
    strict_equal,
    to_json_safe,
)


class SplitKey(unittest.TestCase):
    def test_string(self):
        self.assertEqual(split_key("a:b:0"), ["a", "b", "0"])

    def test_list_with_colon(self):
        self.assertEqual(split_key(["a:b", 0]), ["a:b", 0])

    def test_none(self):
        self.assertEqual(split_key(None), [])

    def test_invalid_first(self):
        for bad in ("", [0, "a"], ":a"):
            with self.assertRaises(TreeError):
                split_key(bad)

    def test_bool_element(self):
        with self.assertRaises(TreeError):
            split_key(["a", True])


class GetSetDelete(unittest.TestCase):
    def setUp(self):
        self.tree = {"a": {"b": [10, {"c": 1}], "0": "zero"}}

    def test_get(self):
        self.assertEqual(get_in(self.tree, ["a", "b", "1", "c"]), 1)
        self.assertEqual(get_in(self.tree, ["a", "b", 1, "c"]), 1)
        self.assertEqual(get_in(self.tree, ["a", "0"]), "zero")  # digit key on dict stays a string key
        self.assertIs(get_in(self.tree, ["a", "x"]), MISSING)
        self.assertIs(get_in(self.tree, ["a", "b", "5"]), MISSING)
        self.assertIs(get_in(self.tree, ["a", "b", "0", "deeper"]), MISSING)

    def test_set_creates_dicts(self):
        tree = {}
        set_in(tree, ["x", "y", "z"], 1)
        self.assertEqual(tree, {"x": {"y": {"z": 1}}})

    def test_set_array(self):
        set_in(self.tree, ["a", "b", "0"], 11)
        set_in(self.tree, ["a", "b", "2"], 12)  # append
        self.assertEqual(self.tree["a"]["b"], [11, {"c": 1}, 12])
        with self.assertRaises(TreeError):
            set_in(self.tree, ["a", "b", "9"], 1)
        with self.assertRaises(TreeError):
            set_in(self.tree, ["a", "b", "name"], 1)

    def test_set_into_scalar(self):
        with self.assertRaises(TreeError):
            set_in(self.tree, ["a", "0", "x"], 1)

    def test_delete(self):
        self.assertTrue(delete_in(self.tree, ["a", "b", "0"]))
        self.assertEqual(self.tree["a"]["b"], [{"c": 1}])
        self.assertTrue(delete_in(self.tree, ["a"]))
        self.assertEqual(self.tree, {})
        self.assertFalse(delete_in(self.tree, ["a", "b"]))


class Compare(unittest.TestCase):
    def test_strict(self):
        self.assertFalse(strict_equal(True, 1))
        self.assertFalse(strict_equal(1, 1.0))
        self.assertFalse(strict_equal("1", 1))
        self.assertTrue(strict_equal({"a": [1, {"b": True}]}, {"a": [1, {"b": True}]}))
        self.assertFalse(strict_equal({"a": [1, {"b": True}]}, {"a": [1, {"b": 1}]}))

    def test_merge_dict(self):
        base = {"a": {"x": 1, "y": 2}, "keep": True}
        merged = deep_merge(base, {"a": {"y": 3, "z": 4}})
        self.assertEqual(merged, {"a": {"x": 1, "y": 3, "z": 4}, "keep": True})
        self.assertEqual(base["a"]["y"], 2)  # base unchanged

    def test_merge_existing_value_changes(self):
        # Regression of the old module: changing an existing nested value must be detected.
        base = {"IconViewSettings": {"iconSize": 36.0}}
        merged = deep_merge(base, {"IconViewSettings": {"iconSize": 64.0}})
        self.assertFalse(strict_equal(base, merged))

    def test_merge_array(self):
        self.assertEqual(deep_merge([1, 2], [2, 3]), [1, 2, 3])
        self.assertEqual(deep_merge([1], [True]), [1, True])  # strict: True is not 1

    def test_merge_scalar_replaces(self):
        self.assertEqual(deep_merge({"a": 1}, "x"), "x")


class Cast(unittest.TestCase):
    def test_none(self):
        self.assertEqual(cast(False, None), False)

    def test_bool(self):
        self.assertIs(cast("yes", "bool"), True)
        self.assertIs(cast(0, "bool"), False)
        with self.assertRaises(TreeError):
            cast("maybe", "bool")

    def test_numbers(self):
        self.assertEqual(cast("42", "int"), 42)
        self.assertEqual(cast(3.0, "int"), 3)
        self.assertEqual(type(cast(50, "float")), float)
        for bad, t in ((True, "int"), (3.5, "int"), ("x", "float")):
            with self.assertRaises(TreeError):
                cast(bad, t)

    def test_string(self):
        self.assertEqual(cast(True, "string"), "true")
        self.assertEqual(cast(5, "string"), "5")

    def test_date(self):
        self.assertEqual(cast("2026-12-04T10:00:00Z", "date"), datetime.datetime(2026, 12, 4, 10, 0, 0))
        self.assertEqual(cast("2026-12-04T11:00:00+01:00", "date"), datetime.datetime(2026, 12, 4, 10, 0, 0))

    def test_data(self):
        self.assertEqual(cast("AAFi", "data"), b"\x00\x01b")
        with self.assertRaises(TreeError):
            cast("not base64!", "data")

    def test_containers(self):
        self.assertEqual(cast([1], "array"), [1])
        with self.assertRaises(TreeError):
            cast({"a": 1}, "array")


class Misc(unittest.TestCase):
    def test_check_storable(self):
        check_storable({"a": [1, "x", 1.5, True, b"d", datetime.datetime(2020, 1, 1)]})
        with self.assertRaises(TreeError):
            check_storable({"a": None})
        with self.assertRaises(TreeError):
            check_storable({1: "x"})

    def test_json_safe(self):
        self.assertEqual(
            to_json_safe({"d": b"\x00\x01b", "t": datetime.datetime(2026, 1, 2, 3, 4, 5)}),
            {"d": "AAFi", "t": "2026-01-02T03:04:05Z"},
        )


class DiffLines(unittest.TestCase):
    def test_only_changed_paths(self):
        before = {"View": {"Icon": {"size": 54.0, "grid": 1}, "Bar": [1]}, "Old": True}
        after = {"View": {"Icon": {"size": 60.0, "grid": 1}, "Bar": [1, 2]}, "New": "x"}
        self.assertEqual(diff_lines(before, after), [
            "+ New: \"x\"",
            "- Old: true",
            "- View:Bar: [1]",
            "+ View:Bar: [1, 2]",
            "- View:Icon:size: 54.0",
            "+ View:Icon:size: 60.0",
        ])

    def test_type_change(self):
        self.assertEqual(diff_lines({"a": 1}, {"a": True}), ["- a: 1", "+ a: true"])


if __name__ == "__main__":
    unittest.main()
