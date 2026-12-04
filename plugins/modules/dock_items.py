#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026, Matthias Hollerbach (@kinglouie)
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import annotations

DOCUMENTATION = r"""
module: dock_items
short_description: Set the applications, folders and spacers in the macOS Dock
version_added: 1.0.0
description:
  - Replaces the items of the Dock's application section (C(persistent-apps)) and/or of the
    section on the right side (C(persistent-others)) with the given items, in this order.
  - Set both sections in one task. The Dock is restarted once and the result is verified,
    because a Dock that is just restarting may overwrite changes made in the meantime.
  - Items are compared by type, path and folder options only. Data the Dock adds by itself
    (bookmarks, GUIDs, dates) does not cause changes.
  - Paths that do not exist are skipped with a warning, so the module can run before all
    applications are installed.
  - Symbolic links are resolved, otherwise the Dock shows an alias badge (e.g. C(/Applications/Safari.app)
    on macOS 27 is a link into the Safari cryptex).
  - No dependency on C(dockutil). The Dock is restarted when the items changed.
author:
  - Matthias Hollerbach (@kinglouie)
options:
  apps:
    description:
      - Items of the application section in order. Not changed if omitted.
      - An item is a path (C(~) is expanded), C(spacer) or C(small_spacer).
      - Or a dict with C(path) and optional C(label), and for folders C(display) (V(stack), V(folder)),
        C(view) (V(auto), V(fan), V(grid), V(list)) and C(sort) (V(name), V(added), V(modified), V(created), V(kind)).
    type: list
    elements: raw
  others:
    description: Items of the section next to the trash in order, like O(apps). Not changed if omitted.
    type: list
    elements: raw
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
- name: Dock items
  kinglouie.macos.dock_items:
    apps:
      - /System/Applications/Mail.app
      - spacer
      - /Applications/Safari.app
    others:
      - { path: ~/Downloads, display: stack, view: grid, sort: added }
"""

RETURN = r"""
dock:
  description: Paths of the items per section after the module ran (spacers as C(spacer)/C(small_spacer)).
  returned: always
  type: dict
  sample: { apps: [/System/Applications/Mail.app, spacer], others: [/Users/me/Downloads] }
missing:
  description: Paths that do not exist and were skipped.
  returned: always
  type: list
  elements: str
"""

import difflib
import os
import time
from urllib.parse import quote, unquote

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.kinglouie.macos.plugins.module_utils.cfprefs import CFPrefsError, Preferences

KEYS = {"apps": "persistent-apps", "others": "persistent-others"}
SPACERS = {"spacer": "spacer-tile", "small_spacer": "small-spacer-tile"}
DISPLAY = {"stack": 0, "folder": 1}
VIEW = {"auto": 0, "fan": 1, "grid": 2, "list": 3}
SORT = {"name": 1, "added": 2, "modified": 3, "created": 4, "kind": 5}
FOLDER_OPTIONS = ("arrangement", "displayas", "showas")


class ItemError(Exception):
    pass


def _url(path):
    url = "file://" + quote(path)
    return url + "/" if os.path.isdir(path) and not url.endswith("/") else url


def _path_from_url(url):
    if not url.startswith("file://"):
        return url
    return unquote(url[len("file://"):]).rstrip("/") or "/"


def build_tile(item):
    """Return (tile dict, path) or (None, path) if the path does not exist."""
    if isinstance(item, str) and item in SPACERS:
        return {"tile-data": {}, "tile-type": SPACERS[item]}, item
    spec = {"path": item} if isinstance(item, str) else dict(item or {})
    unknown = set(spec) - {"path", "label", "display", "view", "sort"}
    if unknown or "path" not in spec:
        raise ItemError("Invalid item %r: needs path, allowed keys: path, label, display, view, sort" % (item,))
    given = os.path.normpath(os.path.expanduser(str(spec["path"])))
    if not os.path.exists(given):
        return None, given
    # Symlinks (e.g. /Applications/Safari.app on macOS 27) would show an alias badge in the Dock.
    path = os.path.realpath(given)
    name = os.path.basename(given)
    label = str(spec.get("label") or (name[:-4] if name.endswith(".app") else name))
    data = {"file-data": {"_CFURLString": _url(path), "_CFURLStringType": 15}, "file-label": label}
    is_folder = os.path.isdir(path) and not path.endswith(".app")
    if is_folder:
        for opt, table, key in (("display", DISPLAY, "displayas"), ("view", VIEW, "showas"), ("sort", SORT, "arrangement")):
            value = spec.get(opt)
            if value is not None:
                if value not in table:
                    raise ItemError("Invalid %s %r for %s, allowed: %s" % (opt, value, path, ", ".join(table)))
                data[key] = table[value]
        data["file-type"] = 2
        return {"tile-data": data, "tile-type": "directory-tile"}, path
    for opt in ("display", "view", "sort"):
        if opt in spec:
            raise ItemError("%s is only allowed for folders (%s)" % (opt, path))
    return {"tile-data": data, "tile-type": "file-tile"}, path


def signature(tile):
    """What identifies a tile for comparison: type, path and folder options."""
    tile_type = tile.get("tile-type")
    data = tile.get("tile-data") or {}
    if tile_type in SPACERS.values():
        return (tile_type,)
    url = (data.get("file-data") or {}).get("_CFURLString", "")
    options = tuple(data.get(k) for k in FOLDER_OPTIONS) if tile_type == "directory-tile" else ()
    return (tile_type, _path_from_url(url)) + options


def describe(tile):
    if tile.get("tile-type") in SPACERS.values():
        return [k for k, v in SPACERS.items() if v == tile["tile-type"]][0]
    return signature(tile)[1]


def read_section(prefs, key):
    prefs.sync()
    return prefs.read(key) or []


def main():
    module = AnsibleModule(
        argument_spec=dict(
            apps=dict(type="list", elements="raw"),
            others=dict(type="list", elements="raw"),
        ),
        required_one_of=[("apps", "others")],
        supports_check_mode=True,
    )
    wanted, missing = {}, []
    try:
        for section, key in KEYS.items():
            if module.params[section] is None:
                continue
            tiles = []
            for item in module.params[section]:
                tile, path = build_tile(item)
                if tile is None:
                    missing.append(path)
                else:
                    tiles.append(tile)
            wanted[section] = tiles
        prefs = Preferences("com.apple.dock")
        current = {section: read_section(prefs, KEYS[section]) for section in wanted}
    except (ItemError, CFPrefsError) as e:
        module.fail_json(msg=str(e))

    for path in missing:
        module.warn("Dock item skipped, path does not exist: %s" % path)

    def differs(section, tiles):
        return [signature(t) for t in tiles] != [signature(t) for t in wanted[section]]

    changed_sections = [s for s in wanted if differs(s, current[s])]
    result = dict(changed=bool(changed_sections), missing=missing,
                  dock={s: [describe(t) for t in wanted[s]] for s in wanted})
    if changed_sections and module._diff:
        # Compact diff: the new order with removed (-) and added (+) items (Ansible prints it as is).
        result["diff"] = dict(prepared="".join(
            "Dock %s\n%s" % (s, "".join("  %s\n" % line for line in difflib.ndiff(
                [describe(t) for t in current[s]], [describe(t) for t in wanted[s]]) if not line.startswith("?")))
            for s in changed_sections))
    if changed_sections and not module.check_mode:
        # A Dock that is (re)starting writes its state back and may overwrite our change: retry.
        pending = changed_sections
        for _attempt in range(5):
            try:
                for section in pending:
                    prefs.write(KEYS[section], wanted[section])
            except CFPrefsError as e:
                module.fail_json(msg=str(e))
            module.run_command(["/usr/bin/killall", "Dock"])
            time.sleep(2)
            pending = [s for s in pending if differs(s, read_section(prefs, KEYS[s]))]
            if not pending:
                break
        if pending:
            module.fail_json(msg="The Dock did not keep the items of: %s" % ", ".join(pending), **result)
    module.exit_json(**result)


if __name__ == "__main__":
    main()
