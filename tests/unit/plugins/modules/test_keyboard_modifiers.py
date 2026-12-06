from __future__ import annotations

import unittest

from ansible_collections.kinglouie.macos.plugins.modules.keyboard_modifiers import (
    DST,
    SRC,
    MappingError,
    build_pairs,
    describe,
    device_id,
    normalize,
)

CTRL_L, CTRL_R, CMD_L, CMD_R = 0x7000000E0, 0x7000000E4, 0x7000000E3, 0x7000000E7
CAPS = 0x700000039


class Pairs(unittest.TestCase):
    def test_swap_control_command_both_sides(self):
        pairs = build_pairs({"control": "command", "command": "control"})
        self.assertEqual(normalize(pairs), sorted([(CTRL_L, CMD_L), (CTRL_R, CMD_R), (CMD_L, CTRL_L), (CMD_R, CTRL_R)]))

    def test_matches_system_settings(self):
        # As System Settings stored it for a Keychron keyboard (different order).
        stored = [{DST: 30064771299, SRC: 30064771296}, {DST: 30064771300, SRC: 30064771303},
                  {DST: 30064771296, SRC: 30064771299}, {DST: 30064771303, SRC: 30064771300}]
        self.assertEqual(normalize(stored), normalize(build_pairs({"control": "command", "command": "control"})))

    def test_single_and_double_keys(self):
        self.assertEqual(normalize(build_pairs({"caps_lock": "control"})), [(CAPS, CTRL_L)])
        self.assertEqual(normalize(build_pairs({"control": "caps_lock"})), sorted([(CTRL_L, CAPS), (CTRL_R, CAPS)]))

    def test_identity_and_empty(self):
        self.assertEqual(build_pairs({"option": "option"}), [])
        self.assertEqual(build_pairs({}), [])
        self.assertEqual(normalize(None), [])

    def test_unknown_key(self):
        with self.assertRaises(MappingError):
            build_pairs({"control": "hyper"})

    def test_describe(self):
        self.assertEqual(describe(build_pairs({"caps_lock": "control"})), "caps_lock -> control")
        self.assertEqual(describe([]), "defaults")


class DeviceId(unittest.TestCase):
    def test_numbers_and_strings(self):
        self.assertEqual(device_id(0x3434, "vendor_id"), 13364)
        self.assertEqual(device_id("0xd030", "product_id"), 53296)
        self.assertEqual(device_id("2848", "product_id"), 2848)

    def test_invalid(self):
        for value in ("abc", None, 0x10000, -1):
            with self.assertRaises(MappingError):
                device_id(value, "vendor_id")


if __name__ == "__main__":
    unittest.main()
