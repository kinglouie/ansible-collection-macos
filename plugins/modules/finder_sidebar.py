#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026, Matthias Hollerbach (@kinglouie)
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import annotations

DOCUMENTATION = r"""
module: finder_sidebar
short_description: Set the favorites in the Finder sidebar and hide the home folder under Locations
version_added: 1.0.0
description:
  - Replaces the favorites in the Finder sidebar with the given folders, in this order. Favorites that
    are not listed are removed (e.g. Documents).
  - Shows or hides the home folder in the Locations section of the sidebar. Nothing else in Locations is changed.
  - The sidebar lists are files of C(sharedfilelistd) in C(~/Library/Application Support/com.apple.sharedfilelist)
    (C(FavoriteItems.sfl4), C(FavoriteVolumes.sfl4)), keyed archives with one bookmark per item. The module
    stops C(sharedfilelistd), writes the file, and restarts Finder. The result is verified.
  - Favorites are compared by path. Entries that stay keep their bookmark (with the name Finder stored, e.g.
    the localized name), new ones get a new bookmark. The home folder is marked as such, like Finder does.
  - Paths that do not exist are skipped with a warning.
  - No dependency beyond the Python standard library (bookmarks through CoreFoundation with ctypes).
author:
  - Matthias Hollerbach (@kinglouie)
options:
  favorites:
    description: Folders (or files) in the Favorites section in order (C(~) is expanded). Not changed if omitted.
    type: list
    elements: path
  home_in_locations:
    description:
      - Whether the home folder is shown in the Locations section. Not changed if omitted.
      - Useful with the home folder in O(favorites), so it is not shown twice.
    type: bool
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
- name: Finder sidebar
  kinglouie.macos.finder_sidebar:
    favorites: [~/dev, "~", ~/Downloads, ~/Desktop, /Applications]
    home_in_locations: false
"""

RETURN = r"""
favorites:
  description: Paths of the favorites after the module ran (only when O(favorites) is given).
  returned: when favorites is given
  type: list
  elements: str
missing:
  description: Paths that do not exist and were skipped.
  returned: always
  type: list
  elements: str
"""

import ctypes
import ctypes.util
import difflib
import os
import plistlib
import time
import uuid

from ansible.module_utils.basic import AnsibleModule

SFL_DIR = "~/Library/Application Support/com.apple.sharedfilelist"
FAVORITES_FILE = "com.apple.LSSharedFileList.FavoriteItems.sfl4"
VOLUMES_FILE = "com.apple.LSSharedFileList.FavoriteVolumes.sfl4"
SPECIAL = "com.apple.LSSharedFileList.SpecialItemIdentifier"
IS_HOME = "com.apple.LSSharedFileList.IsHome"
DEFAULT_PROPERTIES = {"com.apple.LSSharedFileList.ForceTemplateIcons": True}

# Bookmark options as Finder uses them: no sandbox extension in the bookmark; resolve without UI or mounting.
BOOKMARK_CREATE = 1 << 29  # kCFURLBookmarkCreationWithoutImplicitSecurityScope
BOOKMARK_RESOLVE = (1 << 8) | (1 << 9)  # kCFURLBookmarkResolutionWithoutUIMask | WithoutMountingMask


class SidebarError(Exception):
    pass


# --- Keyed archive (NSKeyedArchiver) with dictionaries, arrays, dates and plist scalars --------------------


class NSDate:
    """An NSDate inside an archive (seconds since 2001-01-01), kept as is."""

    def __init__(self, time_value):
        self.time = time_value

    def __eq__(self, other):
        return isinstance(other, NSDate) and other.time == self.time


def unarchive(data):
    """Decode a keyed archive into dicts, lists and scalars."""
    doc = plistlib.loads(data)
    if doc.get("$archiver") != "NSKeyedArchiver":
        raise SidebarError("Not a keyed archive")
    objects = doc["$objects"]

    def decode(ref):
        obj = objects[ref.data] if isinstance(ref, plistlib.UID) else ref
        if isinstance(obj, str) and obj == "$null":
            return None
        if not isinstance(obj, dict):
            return obj
        cls = objects[obj["$class"].data]["$classname"]
        if cls in ("NSDictionary", "NSMutableDictionary"):
            return {decode(k): decode(v) for k, v in zip(obj["NS.keys"], obj["NS.objects"])}
        if cls in ("NSArray", "NSMutableArray"):
            return [decode(v) for v in obj["NS.objects"]]
        if cls == "NSDate":
            return NSDate(obj["NS.time"])
        raise SidebarError("Unsupported class in archive: %s" % cls)

    return decode(doc["$top"]["root"])


def archive(root):
    """Encode dicts, lists and scalars as a binary keyed archive."""
    objects = ["$null"]
    classes = {}

    def add(obj):
        objects.append(obj)
        return plistlib.UID(len(objects) - 1)

    def cls(name, parents):
        if name not in classes:
            classes[name] = add({"$classname": name, "$classes": [name] + parents})
        return classes[name]

    def encode(value):
        if value is None:
            return plistlib.UID(0)
        if isinstance(value, dict):
            obj = {"NS.keys": [], "NS.objects": []}
            ref = add(obj)
            obj["NS.keys"] = [encode(k) for k in value]
            obj["NS.objects"] = [encode(v) for v in value.values()]
            obj["$class"] = cls("NSDictionary", ["NSObject"])
            return ref
        if isinstance(value, list):
            obj = {"NS.objects": []}
            ref = add(obj)
            obj["NS.objects"] = [encode(v) for v in value]
            obj["$class"] = cls("NSArray", ["NSObject"])
            return ref
        if isinstance(value, NSDate):
            return add({"NS.time": value.time, "$class": cls("NSDate", ["NSObject"])})
        return add(value)

    top = encode(root)
    doc = {"$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": top}, "$objects": objects}
    return plistlib.dumps(doc, fmt=plistlib.FMT_BINARY)


# --- Bookmarks ---------------------------------------------------------------------------------------------


class Bookmarks:
    def __init__(self):
        ref = ctypes.c_void_p
        self.cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
        for name, restype, args in (
            ("CFURLCreateFromFileSystemRepresentation", ref, [ref, ctypes.c_char_p, ctypes.c_long, ctypes.c_bool]),
            ("CFURLCreateBookmarkData", ref, [ref, ref, ctypes.c_ulong, ref, ref, ref]),
            ("CFURLCreateByResolvingBookmarkData", ref, [ref, ref, ctypes.c_ulong, ref, ref, ref, ref]),
            ("CFURLGetFileSystemRepresentation", ctypes.c_bool, [ref, ctypes.c_bool, ctypes.c_char_p, ctypes.c_long]),
            ("CFDataCreate", ref, [ref, ctypes.c_char_p, ctypes.c_long]),
            ("CFDataGetLength", ctypes.c_long, [ref]),
            ("CFDataGetBytePtr", ref, [ref]),
            ("CFRelease", None, [ref]),
        ):
            fn = getattr(self.cf, name)
            fn.restype = restype
            fn.argtypes = args

    def create(self, path):
        raw = path.encode("utf-8")
        url = self.cf.CFURLCreateFromFileSystemRepresentation(None, raw, len(raw), os.path.isdir(path))
        data = self.cf.CFURLCreateBookmarkData(None, url, BOOKMARK_CREATE, None, None, None) if url else None
        if url:
            self.cf.CFRelease(url)
        if not data:
            raise SidebarError("Cannot create a bookmark for %s" % path)
        try:
            return ctypes.string_at(self.cf.CFDataGetBytePtr(data), self.cf.CFDataGetLength(data))
        finally:
            self.cf.CFRelease(data)

    def resolve(self, bookmark):
        """Path of a bookmark, or None if it cannot be resolved (e.g. the folder is gone)."""
        if not bookmark:
            return None
        data = self.cf.CFDataCreate(None, bookmark, len(bookmark))
        url = self.cf.CFURLCreateByResolvingBookmarkData(None, data, BOOKMARK_RESOLVE, None, None, None, None)
        self.cf.CFRelease(data)
        if not url:
            return None
        buf = ctypes.create_string_buffer(4096)
        ok = self.cf.CFURLGetFileSystemRepresentation(url, True, buf, len(buf))
        self.cf.CFRelease(url)
        return buf.value.decode("utf-8").rstrip("/") or "/" if ok else None


# --- Planning (pure, unit tested) --------------------------------------------------------------------------


def wanted_paths(favorites, exists=os.path.exists):
    """Normalized paths of the wanted favorites and the missing ones."""
    paths, missing = [], []
    for item in favorites:
        path = os.path.realpath(os.path.expanduser(str(item)))
        if not exists(path):
            missing.append(path)
        elif path not in paths:
            paths.append(path)
    return paths, missing


def build_items(paths, current_items, home, new_bookmark, new_uuid=lambda: str(uuid.uuid4()).upper()):
    """Items for the favorites file. current_items: list of (path, item); existing items are reused."""
    existing = {}
    for path, item in current_items:
        if path and path not in existing:
            existing[path] = item
    items = []
    for path in paths:
        if path in existing:
            items.append(existing[path])
            continue
        props = {SPECIAL: IS_HOME} if path == home else {}
        items.append({"visibility": 0, "CustomItemProperties": props, "Bookmark": new_bookmark(path), "uuid": new_uuid()})
    return items


def home_item(volumes):
    for item in (volumes or {}).get("items") or []:
        if (item.get("CustomItemProperties") or {}).get(SPECIAL) == IS_HOME:
            return item
    return None


def display(path, home):
    if path is None:
        return "(unresolvable)"
    if path == home:
        return "~"
    return "~" + path[len(home):] if path.startswith(home + "/") else path


# --- Module ------------------------------------------------------------------------------------------------


def sfl_path(name):
    return os.path.join(os.path.expanduser(SFL_DIR), name)


def read_archive(name):
    path = sfl_path(name)
    if not os.path.exists(path):
        return None
    with open(path, "rb") as f:
        return unarchive(f.read())


def write_archive(name, root):
    path = sfl_path(name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(archive(root))
    os.replace(tmp, path)


def main():
    module = AnsibleModule(
        argument_spec=dict(
            favorites=dict(type="list", elements="path"),
            home_in_locations=dict(type="bool"),
        ),
        required_one_of=[("favorites", "home_in_locations")],
        supports_check_mode=True,
    )
    home = os.path.realpath(os.path.expanduser("~"))
    bookmarks = Bookmarks()
    result = dict(changed=False, missing=[])
    diff_lines = []
    writes = []

    try:
        if module.params["favorites"] is not None:
            paths, missing = wanted_paths(module.params["favorites"])
            result["missing"] = missing
            for path in missing:
                module.warn("Sidebar favorite skipped, path does not exist: %s" % path)
            current = read_archive(FAVORITES_FILE)
            # No file yet: macOS shows its default favorites (Recents, Applications, Desktop, Documents, Downloads).
            current_items = [(bookmarks.resolve(i.get("Bookmark")), i) for i in (current or {}).get("items") or []]
            current_paths = [p for p, _i in current_items]
            result["favorites"] = paths
            if current is None or current_paths != paths:
                before = [display(p, home) for p in current_paths] if current is not None else ["(macOS default)"]
                diff_lines.append("Finder sidebar favorites\n" + "".join(
                    "  %s\n" % line for line in difflib.ndiff(before, [display(p, home) for p in paths])
                    if not line.startswith("?")))
                root = {
                    "items": build_items(paths, current_items, home, bookmarks.create),
                    "properties": (current or {}).get("properties") or dict(DEFAULT_PROPERTIES),
                }
                writes.append((FAVORITES_FILE, root, lambda: [bookmarks.resolve(i.get("Bookmark")) for i in
                                                              (read_archive(FAVORITES_FILE) or {}).get("items") or []] == paths))

        if module.params["home_in_locations"] is not None:
            want = 0 if module.params["home_in_locations"] else 1
            volumes = read_archive(VOLUMES_FILE)
            item = home_item(volumes)
            if item is None:
                module.warn("Home folder not found in the sidebar locations (%s), not changed. "
                            "Finder creates the list when it first runs." % VOLUMES_FILE)
            elif item.get("visibility") != want:
                item["visibility"] = want
                diff_lines.append("Finder sidebar locations\n  home folder: %s\n"
                                  % ("shown" if want == 0 else "hidden"))
                writes.append((VOLUMES_FILE, volumes, lambda: (home_item(read_archive(VOLUMES_FILE)) or {}).get("visibility") == want))
    except (SidebarError, OSError, plistlib.InvalidFileException) as e:
        module.fail_json(msg=str(e))

    result["changed"] = bool(writes)
    if diff_lines and module._diff:
        result["diff"] = dict(prepared="".join(diff_lines))

    if writes and not module.check_mode:
        # sharedfilelistd keeps the lists in memory and writes them back: stop it before and after writing,
        # then restart Finder so it asks the daemon again. Retry if a restarting Finder overwrote the change.
        pending = writes
        for _attempt in range(3):
            module.run_command(["/usr/bin/killall", "sharedfilelistd"])
            try:
                for name, root, _verify in pending:
                    write_archive(name, root)
            except (OSError, SidebarError) as e:
                module.fail_json(msg="Cannot write the sidebar list: %s" % e)
            module.run_command(["/usr/bin/killall", "sharedfilelistd"])
            module.run_command(["/usr/bin/killall", "Finder"])
            time.sleep(2)
            pending = [w for w in pending if not w[2]()]
            if not pending:
                break
        if pending:
            module.fail_json(msg="Finder did not keep the sidebar lists: %s" % ", ".join(w[0] for w in pending), **result)
    module.exit_json(**result)


if __name__ == "__main__":
    main()
