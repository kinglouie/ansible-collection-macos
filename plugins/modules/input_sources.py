#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026, Matthias Hollerbach (@kinglouie)
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import annotations

DOCUMENTATION = r"""
module: input_sources
short_description: Enable and select keyboard input sources (layouts) on macOS
version_added: 1.0.0
description:
  - Enables keyboard input sources and selects the current one through the Text Input Sources API
    (C(TISEnableInputSource), C(TISSelectInputSource)). Takes effect immediately, no logout needed.
  - Input sources are given by their identifier (C(com.apple.keylayout.ABC)) or by their name as shown in
    System Settings (C(EurKEY Next)). Identifiers of third-party layouts may change between versions, the
    name is usually stable.
  - Layouts installed after login (e.g. by a Homebrew cask) are not known to macOS until the next login.
    If a source is not found, the module registers the bundles in C(/Library/Keyboard Layouts),
    C(~/Library/Keyboard Layouts) and the C(Input Methods) folders and looks again.
  - Other input sources are left as they are.
  - No dependency beyond the Python standard library.
author:
  - Matthias Hollerbach (@kinglouie)
options:
  enabled:
    description: Input sources to enable (identifier or name).
    type: list
    elements: str
    default: []
  selected:
    description: Input source to select as the current keyboard input source (identifier or name). Is enabled if needed.
    type: str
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
- name: EurKEY as keyboard layout
  kinglouie.macos.input_sources:
    enabled: [com.apple.keylayout.ABC]
    selected: EurKEY Next
"""

RETURN = r"""
enabled:
  description: Identifiers of all enabled keyboard input sources after the module ran.
  returned: always
  type: list
  elements: str
selected:
  description: Identifier of the selected keyboard input source after the module ran.
  returned: always
  type: str
"""

import ctypes
import ctypes.util
import glob
import os

from ansible.module_utils.basic import AnsibleModule

UTF8 = 0x08000100
BUNDLE_DIRS = ("/Library/Keyboard Layouts", "~/Library/Keyboard Layouts", "/Library/Input Methods", "~/Library/Input Methods")


class TISError(Exception):
    pass


class TextInputSources:
    def __init__(self):
        ref = ctypes.c_void_p
        self.cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
        self.carbon = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/Carbon.framework/Carbon")
        for lib, name, restype, args in (
            (self.cf, "CFArrayGetCount", ctypes.c_long, [ref]),
            (self.cf, "CFArrayGetValueAtIndex", ref, [ref, ctypes.c_long]),
            (self.cf, "CFStringGetCString", ctypes.c_bool, [ref, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]),
            (self.cf, "CFBooleanGetValue", ctypes.c_bool, [ref]),
            (self.cf, "CFURLCreateFromFileSystemRepresentation", ref, [ref, ctypes.c_char_p, ctypes.c_long, ctypes.c_bool]),
            (self.cf, "CFRelease", None, [ref]),
            (self.carbon, "TISCreateInputSourceList", ref, [ref, ctypes.c_bool]),
            (self.carbon, "TISGetInputSourceProperty", ref, [ref, ref]),
            (self.carbon, "TISCopyCurrentKeyboardInputSource", ref, []),
            (self.carbon, "TISRegisterInputSource", ctypes.c_int32, [ref]),
            (self.carbon, "TISEnableInputSource", ctypes.c_int32, [ref]),
            (self.carbon, "TISSelectInputSource", ctypes.c_int32, [ref]),
        ):
            fn = getattr(lib, name)
            fn.restype = restype
            fn.argtypes = args
        self.p_id = self._symbol("kTISPropertyInputSourceID")
        self.p_name = self._symbol("kTISPropertyLocalizedName")
        self.p_enabled = self._symbol("kTISPropertyInputSourceIsEnabled")
        self.p_category = self._symbol("kTISPropertyInputSourceCategory")
        self.keyboard_category = "TISCategoryKeyboardInputSource"
        self._list = None

    def _symbol(self, name):
        return ctypes.c_void_p.in_dll(self.carbon, name).value

    def _str(self, ref):
        if not ref:
            return None
        buf = ctypes.create_string_buffer(1024)
        return buf.value.decode("utf-8") if self.cf.CFStringGetCString(ref, buf, len(buf), UTF8) else None

    def sources(self):
        """Keyboard input sources as dicts with id, name, enabled and ref (valid until the next call)."""
        if self._list:
            self.cf.CFRelease(self._list)
        self._list = self.carbon.TISCreateInputSourceList(None, True)
        result = []
        for i in range(self.cf.CFArrayGetCount(self._list)):
            src = self.cf.CFArrayGetValueAtIndex(self._list, i)
            if self._str(self.carbon.TISGetInputSourceProperty(src, self.p_category)) != self.keyboard_category:
                continue
            enabled = self.carbon.TISGetInputSourceProperty(src, self.p_enabled)
            result.append(dict(
                id=self._str(self.carbon.TISGetInputSourceProperty(src, self.p_id)),
                name=self._str(self.carbon.TISGetInputSourceProperty(src, self.p_name)),
                enabled=bool(enabled) and self.cf.CFBooleanGetValue(enabled),
                ref=src,
            ))
        return result

    def current(self):
        src = self.carbon.TISCopyCurrentKeyboardInputSource()
        try:
            return dict(id=self._str(self.carbon.TISGetInputSourceProperty(src, self.p_id)),
                        name=self._str(self.carbon.TISGetInputSourceProperty(src, self.p_name)))
        finally:
            self.cf.CFRelease(src)

    def register_bundles(self):
        for folder in BUNDLE_DIRS:
            for path in sorted(glob.glob(os.path.join(os.path.expanduser(folder), "*.bundle"))):
                raw = path.encode("utf-8")
                url = self.cf.CFURLCreateFromFileSystemRepresentation(None, raw, len(raw), True)
                self.carbon.TISRegisterInputSource(url)
                self.cf.CFRelease(url)

    def _call(self, name, src):
        status = getattr(self.carbon, name)(src["ref"])
        if status != 0:
            raise TISError("%s failed for %s (status %d)" % (name, src["id"], status))

    def enable(self, src):
        self._call("TISEnableInputSource", src)

    def select(self, src):
        self._call("TISSelectInputSource", src)


def matches(src, wanted):
    wanted = wanted.lower()
    return (src.get("id") or "").lower() == wanted or (src.get("name") or "").lower() == wanted


def find(sources, wanted):
    """Best source for an identifier or name: an enabled one first. None if not found."""
    found = [s for s in sources if matches(s, wanted)]
    found.sort(key=lambda s: not s["enabled"])
    return found[0] if found else None


def is_enabled(sources, wanted):
    """Enabling a layout may enable it under another identifier with the same name: compare by match."""
    return any(s["enabled"] for s in sources if matches(s, wanted))


def main():
    module = AnsibleModule(
        argument_spec=dict(enabled=dict(type="list", elements="str", default=[]), selected=dict(type="str")),
        required_one_of=[("enabled", "selected")],
        supports_check_mode=True,
    )
    wanted = list(module.params["enabled"])
    selected = module.params["selected"]
    if selected and selected not in wanted:
        wanted.append(selected)
    try:
        tis = TextInputSources()
        sources = tis.sources()
        if any(find(sources, w) is None for w in wanted):
            tis.register_bundles()
            sources = tis.sources()
        missing = [w for w in wanted if find(sources, w) is None]
        if missing:
            module.fail_json(msg="Input source not found: %s" % ", ".join(missing))

        to_enable = [w for w in wanted if not is_enabled(sources, w)]
        current = before = tis.current()
        to_select = selected if selected and not matches(current, selected) else None
        changed = bool(to_enable or to_select)
        if changed and not module.check_mode:
            for w in to_enable:
                tis.enable(find(sources, w))
            if to_select:
                tis.select(find(tis.sources(), to_select))
            sources = tis.sources()
            still = [w for w in wanted if not is_enabled(sources, w)]
            if still:
                module.fail_json(msg="Input source not enabled: %s" % ", ".join(still))
            if selected and not matches(tis.current(), selected):
                module.fail_json(msg="Input source not selected: %s" % selected)
            current = tis.current()
    except TISError as e:
        module.fail_json(msg=str(e))

    result = dict(changed=changed, enabled=sorted(s["id"] for s in sources if s["enabled"]),
                  selected=current["id"] if not (changed and module.check_mode) else to_select)
    if changed and module._diff:
        lines = ["  + enabled: %s\n" % w for w in to_enable]
        if to_select:
            lines.append("  - selected: %s\n  + selected: %s\n" % (before["name"], to_select))
        result["diff"] = dict(prepared="Input sources\n" + "".join(lines))
    module.exit_json(**result)


if __name__ == "__main__":
    main()
