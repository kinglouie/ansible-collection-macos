#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026, Matthias Hollerbach (@kinglouie)
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import annotations

DOCUMENTATION = r"""
module: keyboard_modifiers
short_description: Remap modifier keys per keyboard on macOS
version_added: 1.0.0
description:
  - Sets the modifier key mapping of keyboards like System Settings > Keyboard > Keyboard Shortcuts >
    Modifier Keys, e.g. swapping Control and Command on a keyboard with a Windows layout.
  - The mapping belongs to a keyboard model (vendor and product ID) and is stored per Mac
    (C(NSGlobalDomain), current host, C(com.apple.keyboard.modifiermapping.<vendor>-<product>-0)).
    Keyboards that are not listed are not changed.
  - Like System Settings, a key is remapped on both sides (left and right Control, ...).
  - The mapping takes effect after the next login (applying it to connected keyboards with C(hidutil) has no
    effect on macOS 27).
  - Find the IDs with C(hidutil list -m keyboard).
author:
  - Matthias Hollerbach (@kinglouie)
options:
  keyboards:
    description: Keyboards and their mapping.
    type: list
    elements: dict
    required: true
    suboptions:
      vendor_id:
        description: USB vendor ID (number, e.g. C(0x3434)).
        type: raw
        required: true
      product_id:
        description: USB product ID (number, e.g. C(0xd030)).
        type: raw
        required: true
      map:
        description:
          - "Key to key, e.g. C({control: command, command: control}). An empty dict restores the defaults."
          - Keys are V(caps_lock), V(control), V(option), V(command) and V(fn).
        type: dict
        required: true
attributes:
  check_mode:
    description: Can run in check mode and return changed status prediction without modifying target.
    support: full
  diff_mode:
    description: Returns details on what has changed (or possibly needs changing in check mode).
    support: full
  platform:
    description: Only macOS is supported.
    support: full
    platforms: darwin
requirements:
  - macOS
"""

EXAMPLES = r"""
- name: Swap Control and Command on a Keychron keyboard
  kinglouie.macos.keyboard_modifiers:
    keyboards:
      - { vendor_id: 0x3434, product_id: 0xd030, map: { control: command, command: control } }
"""

RETURN = r"""
changed_keyboards:
  description: Keyboards (vendor-product, hex) whose mapping was changed.
  returned: always
  type: list
  elements: str
"""

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.kinglouie.macos.plugins.module_utils.cfprefs import CFPrefsError, Preferences

# HID usages (page 7 = keyboard, page 0xFF = Apple vendor) as macOS stores them, left and right.
KEYS = {
    "caps_lock": (0x700000039,),
    "control": (0x7000000E0, 0x7000000E4),
    "option": (0x7000000E2, 0x7000000E6),
    "command": (0x7000000E3, 0x7000000E7),
    "fn": (0xFF00000003,),
}
NAMES = {code: name for name, codes in KEYS.items() for code in codes}
PREF_KEY = "com.apple.keyboard.modifiermapping.%d-%d-0"
SRC = "HIDKeyboardModifierMappingSrc"
DST = "HIDKeyboardModifierMappingDst"


class MappingError(Exception):
    pass


def device_id(value, what):
    try:
        number = int(value, 0) if isinstance(value, str) else int(value)
    except (TypeError, ValueError):
        raise MappingError("%s must be a number, got %r" % (what, value))
    if not 0 <= number <= 0xFFFF:
        raise MappingError("%s out of range: %r" % (what, value))
    return number


def build_pairs(mapping):
    """List of {Src, Dst} dicts for a mapping like {control: command}, both sides of each key."""
    pairs = []
    for src_name, dst_name in (mapping or {}).items():
        for name in (src_name, dst_name):
            if name not in KEYS:
                raise MappingError("Unknown key %r, allowed: %s" % (name, ", ".join(KEYS)))
        if src_name == dst_name:
            continue
        src_codes, dst_codes = KEYS[src_name], KEYS[dst_name]
        for i, src in enumerate(src_codes):
            # Right key to the right target if the target has two sides, otherwise to the single key.
            dst = dst_codes[i] if i < len(dst_codes) else dst_codes[0]
            pairs.append({SRC: src, DST: dst})
    return pairs


def normalize(pairs):
    """Order-independent form of stored pairs (System Settings stores them in any order)."""
    return sorted((int(p.get(SRC, 0)), int(p.get(DST, 0))) for p in (pairs or []) if isinstance(p, dict))


def describe(pairs):
    names = []
    seen = set()
    for src, dst in normalize(pairs):
        item = "%s -> %s" % (NAMES.get(src, hex(src)), NAMES.get(dst, hex(dst)))
        if item not in seen:
            seen.add(item)
            names.append(item)
    return ", ".join(names) or "defaults"


def main():
    module = AnsibleModule(
        argument_spec=dict(
            keyboards=dict(type="list", elements="dict", required=True, options=dict(
                vendor_id=dict(type="raw", required=True),
                product_id=dict(type="raw", required=True),
                map=dict(type="dict", required=True),
            )),
        ),
        supports_check_mode=True,
    )
    try:
        prefs = Preferences("NSGlobalDomain", host="currentHost")
        prefs.sync()
        plan = []
        for kb in module.params["keyboards"]:
            vendor = device_id(kb["vendor_id"], "vendor_id")
            product = device_id(kb["product_id"], "product_id")
            pairs = build_pairs(kb["map"])
            key = PREF_KEY % (vendor, product)
            current = prefs.read(key)
            if normalize(current) != normalize(pairs):
                plan.append((vendor, product, key, current, pairs))
    except (MappingError, CFPrefsError) as e:
        module.fail_json(msg=str(e))

    result = dict(changed=bool(plan), changed_keyboards=["%04x-%04x" % (v, p) for v, p, _k, _c, _n in plan])
    if plan and module._diff:
        result["diff"] = dict(prepared="".join(
            "Keyboard %04x-%04x\n  - %s\n  + %s\n" % (v, p, describe(c), describe(n)) for v, p, _k, c, n in plan))
    if plan and not module.check_mode:
        try:
            for _vendor, _product, key, _current, pairs in plan:
                prefs.write(key, pairs or None)
        except CFPrefsError as e:
            module.fail_json(msg=str(e))
    module.exit_json(**result)


if __name__ == "__main__":
    main()
