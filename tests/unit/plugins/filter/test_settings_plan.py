from __future__ import annotations

import os
import unittest

import yaml
from ansible.errors import AnsibleFilterError

from ansible_collections.kinglouie.macos.plugins.filter.settings_plan import catalog_entries, catalog_examples, settings_plan

CATALOG = {
    "dock": {
        "autohide": {"description": "x", "domain": "com.apple.dock", "key": "autohide", "type": "bool", "restart": "Dock"},
        "tile_size": {"description": "x", "domain": "com.apple.dock", "key": "tilesize", "type": "float", "restart": "Dock"},
        "apps": {"description": "x", "domain": "com.apple.dock", "key": "persistent-apps", "type": "array", "restart": "Dock"},
    },
    "finder": {
        "view": {"description": "x", "domain": "com.apple.finder", "key": "FXPreferredViewStyle", "type": "string",
                 "map": {"icon": "icnv", "column": "clmv"}, "restart": "Finder"},
        "icon_view": {
            "description": "x",
            "type": "dict",
            "fields": {"icon_size": {"key": "iconSize", "type": "float"}, "info": {"key": "showItemInfo", "type": "bool"}},
            "targets": [
                {"domain": "com.apple.finder", "key": "DesktopViewSettings:IconViewSettings"},
                {"domain": "com.apple.finder", "key": "FK_StandardViewSettings:IconViewSettings"},
            ],
            "restart": "Finder",
        },
    },
    "input": {
        "keyboard_access": {"description": "x", "domain": "NSGlobalDomain", "key": "AppleKeyboardUIMode",
                            "type": "bool", "map": {True: 2, False: 0}},
    },
    "screensaver": {
        "idle_time": {"description": "x", "domain": "com.apple.screensaver", "host": "currentHost", "key": "idleTime", "type": "int"},
    },
    "login": {
        "show_full_name": {"description": "x", "domain": "com.apple.loginwindow", "user": "anyUser", "key": "SHOWFULLNAME", "type": "bool"},
    },
    "system": {"hostname": {"description": "x", "backend": "scutil", "type": "string"}},
    "corner": {
        # Per-field keys, field map, field domain override, key list and fixed keys.
        "top_left": {"description": "x", "type": "dict", "domain": "com.apple.dock",
                     "fields": {"action": {"key": "wvous-tl-corner", "type": "string", "map": {"desktop": 4}},
                                "modifier": {"key": "wvous-tl-modifier", "type": "string", "map": {"none": 0}}}},
        "updates": {"description": "x", "type": "dict", "domain": "com.apple.SoftwareUpdate",
                    "fields": {"security": {"key": ["CriticalUpdateInstall", "ConfigDataInstall"], "type": "bool"},
                               "apps": {"key": "AutoUpdate", "domain": "com.apple.commerce", "type": "bool"}}},
        "module": {"description": "x", "type": "dict", "domain": "com.apple.screensaver", "host": "currentHost",
                   "key": "moduleDict", "fields": {"name": {"key": "moduleName", "type": "string"}},
                   "fixed": {"type": 0}},
        # Target with its own type and map.
        "style": {"description": "x", "type": "string",
                  "targets": [{"domain": "NSGlobalDomain", "key": "AppleInterfaceStyle", "map": {"dark": "Dark"}},
                              {"domain": "NSGlobalDomain", "key": "AppleInterfaceStyleSwitchesAutomatically",
                               "map": {"dark": False, "auto": True}}]},
    },
}


def calls_by_domain(plan):
    return {(c["domain"], c["host"], c["user"], c.get("key")): c for c in plan["pref_calls"]}


class SettingsPlan(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(settings_plan({}, CATALOG), {"pref_calls": [], "backends": {}})
        self.assertEqual(settings_plan(None, CATALOG, None), {"pref_calls": [], "backends": {}})

    def test_bundled_per_domain_with_types(self):
        plan = settings_plan({"dock": {"autohide": "yes", "tile_size": 48}}, CATALOG)
        self.assertEqual(len(plan["pref_calls"]), 1)
        call = plan["pref_calls"][0]
        self.assertEqual(call["state"], "merge")
        self.assertEqual(call["value"], {"autohide": True, "tilesize": 48.0})
        self.assertIs(type(call["value"]["tilesize"]), float)
        self.assertEqual(call["restart"], ["Dock"])
        self.assertEqual(call["sources"], ["dock.autohide", "dock.tile_size"])

    def test_only_given_keys(self):
        plan = settings_plan({"dock": {"autohide": False}}, CATALOG)
        self.assertEqual(plan["pref_calls"][0]["value"], {"autohide": False})

    def test_map(self):
        plan = settings_plan({"finder": {"view": "column"}, "input": {"keyboard_access": True}}, CATALOG)
        calls = calls_by_domain(plan)
        self.assertEqual(calls[("com.apple.finder", "anyHost", "currentUser", None)]["value"], {"FXPreferredViewStyle": "clmv"})
        self.assertEqual(calls[("NSGlobalDomain", "anyHost", "currentUser", None)]["value"], {"AppleKeyboardUIMode": 2})

    def test_fields_and_targets_nested(self):
        plan = settings_plan({"finder": {"icon_view": {"icon_size": 64}, "view": "icon"}}, CATALOG)
        value = plan["pref_calls"][0]["value"]
        self.assertEqual(value["DesktopViewSettings"], {"IconViewSettings": {"iconSize": 64.0}})
        self.assertEqual(value["FK_StandardViewSettings"], {"IconViewSettings": {"iconSize": 64.0}})
        self.assertEqual(value["FXPreferredViewStyle"], "icnv")

    def test_host_user_separate_calls(self):
        plan = settings_plan({"screensaver": {"idle_time": "300"}, "login": {"show_full_name": True}}, CATALOG)
        calls = calls_by_domain(plan)
        self.assertEqual(calls[("com.apple.screensaver", "currentHost", "currentUser", None)]["value"], {"idleTime": 300})
        self.assertIn(("com.apple.loginwindow", "anyHost", "anyUser", None), calls)

    def test_array_replaces(self):
        plan = settings_plan({"dock": {"apps": ["a"], "autohide": True}}, CATALOG)
        calls = calls_by_domain(plan)
        self.assertEqual(calls[("com.apple.dock", "anyHost", "currentUser", "persistent-apps")]["state"], "present")
        self.assertEqual(calls[("com.apple.dock", "anyHost", "currentUser", None)]["value"], {"autohide": True})

    def test_backend(self):
        plan = settings_plan({"system": {"hostname": "mh-mbp"}}, CATALOG)
        self.assertEqual(plan["pref_calls"], [])
        self.assertEqual(plan["backends"], {"scutil": [{"name": "system.hostname", "value": "mh-mbp", "params": {}}]})

    def test_errors_are_collected(self):
        with self.assertRaises(AnsibleFilterError) as ctx:
            settings_plan({
                "dock": {"autohid": True, "tile_size": "big"},
                "nope": {"x": 1},
                "finder": {"view": "gallery", "icon_view": {"size": 1}},
                "system": "x",
            }, CATALOG)
        msg = str(ctx.exception)
        for expected in ("dock.autohid: unknown setting", "dock.tile_size", "nope: unknown setting",
                         "finder.view: allowed values", "finder.icon_view: unknown fields size", "system: is a section"):
            self.assertIn(expected, msg)

    def test_raw_preferences_merge_into_group(self):
        plan = settings_plan(
            {"dock": {"autohide": True}},
            CATALOG,
            [{"domain": "com.apple.dock", "values": {"show-recents": False}, "restart": "Dock"},
             {"domain": "com.example", "values": {"list": [1]}, "state": "present"}],
        )
        calls = calls_by_domain(plan)
        self.assertEqual(calls[("com.apple.dock", "anyHost", "currentUser", None)]["value"],
                         {"autohide": True, "show-recents": False})
        self.assertEqual(calls[("com.example", "anyHost", "currentUser", "list")]["value"], [1])

    def test_conflict(self):
        with self.assertRaises(AnsibleFilterError) as ctx:
            settings_plan({"dock": {"autohide": True}}, CATALOG,
                          [{"domain": "com.apple.dock", "values": {"autohide": False}}])
        self.assertIn("writes the same preference as dock.autohide", str(ctx.exception))

    def test_raw_invalid(self):
        with self.assertRaises(AnsibleFilterError):
            settings_plan({}, CATALOG, [{"domain": "x"}])
        with self.assertRaises(AnsibleFilterError):
            settings_plan({}, CATALOG, [{"domain": "x", "values": {}, "bogus": 1}])


class CatalogFeatures(unittest.TestCase):
    def value(self, settings, domain, host="anyHost", user="currentUser"):
        return calls_by_domain(settings_plan(settings, CATALOG))[(domain, host, user, None)]["value"]

    def test_per_field_keys_with_map(self):
        self.assertEqual(self.value({"corner": {"top_left": {"action": "desktop"}}}, "com.apple.dock"),
                         {"wvous-tl-corner": 4})

    def test_field_key_list_and_domain_override(self):
        settings = {"corner": {"updates": {"security": True, "apps": False}}}
        self.assertEqual(self.value(settings, "com.apple.SoftwareUpdate"),
                         {"CriticalUpdateInstall": True, "ConfigDataInstall": True})
        self.assertEqual(self.value(settings, "com.apple.commerce"), {"AutoUpdate": False})

    def test_fixed(self):
        self.assertEqual(self.value({"corner": {"module": {"name": "Flurry"}}}, "com.apple.screensaver", "currentHost"),
                         {"moduleDict": {"moduleName": "Flurry", "type": 0}})

    def test_target_maps(self):
        self.assertEqual(self.value({"corner": {"style": "dark"}}, "NSGlobalDomain"),
                         {"AppleInterfaceStyle": "Dark", "AppleInterfaceStyleSwitchesAutomatically": False})

    def test_target_map_missing_value(self):
        with self.assertRaises(AnsibleFilterError):
            settings_plan({"corner": {"style": "light"}}, CATALOG)

    def test_catalog_examples(self):
        catalog = {"a": {"b": {"description": "x", "type": "bool", "example": True},
                         "c": {"description": "x", "type": "int"}}}
        self.assertEqual(catalog_examples(catalog), {"a": {"b": True}})


class RealCatalog(unittest.TestCase):
    """The shipped catalog must be valid: every entry documented and accepted with its example."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "roles", "settings", "vars", "catalog.yml")
        with open(path) as fh:
            cls.catalog = yaml.safe_load(fh)

    def test_entries_have_description_and_example(self):
        for entry in catalog_entries(self.catalog):
            self.assertTrue(entry.get("description"), entry["name"])
            self.assertIn("example", entry, entry["name"])

    def test_readme_is_up_to_date(self):
        import subprocess
        import sys

        root = os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")
        result = subprocess.run([sys.executable, os.path.join(root, "tools", "gen_settings_docs.py"), "--check"],
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_examples_are_valid(self):
        for entry in catalog_entries(self.catalog):
            parts = entry["name"].split(".")
            settings = entry["example"]
            for part in reversed(parts):
                settings = {part: settings}
            settings_plan(settings, self.catalog)


if __name__ == "__main__":
    unittest.main()
