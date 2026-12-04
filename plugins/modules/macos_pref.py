#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2018-2026, Matthias Hollerbach (@kinglouie)
# Copyright (c) 2018, Etienne Desautels (@etienned)
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import annotations

DOCUMENTATION = r"""
module: macos_pref
short_description: Read and write macOS preferences, including nested values
version_added: 1.0.0
description:
  - Reads, writes and deletes macOS preferences through the CoreFoundation
    C(CFPreferences) API, the same API native applications use. Changes go
    through C(cfprefsd), so its caches stay consistent.
  - Unlike C(defaults) and M(community.general.osx_defaults) it can address
    and merge values nested deeply inside dictionaries and arrays, for example
    the view settings in C(com.apple.finder).
  - Preferences of sandboxed applications (for example C(com.apple.Safari)) are
    written to the application's container automatically, like C(defaults) does.
  - Has no dependency beyond the Python standard library. CoreFoundation is
    accessed with C(ctypes).
author:
  - Matthias Hollerbach (@kinglouie)
options:
  domain:
    description:
      - Preference domain, for example C(com.apple.dock).
      - C(NSGlobalDomain) (aliases C(-g), C(Apple Global Domain)) addresses the global domain.
      - An absolute path (C(/path/file.plist) or C(~/path/file.plist)) addresses a plist file directly.
    type: str
    default: NSGlobalDomain
  key:
    description:
      - Key to read, write or delete.
      - Nested values are addressed by joining keys and zero-based array indexes with C(:),
        for example C(FK_StandardViewSettings:IconViewSettings:iconSize).
      - Can also be given as a list, which is needed if a key name contains a colon,
        for example C(["NSToolbar Configuration Browser", "TB Item Identifiers", 0]).
      - Can be omitted with O(state=merge) and a dict O(value), to merge several
        top-level keys of the domain at once, or to read the whole domain.
    type: raw
  value:
    description:
      - Value to set. Can be any YAML value including nested dicts and lists.
      - If omitted (and O(state) is not V(absent)), the current value is read and returned.
      - Dates and binary data must be given with O(type=date) (ISO 8601) or O(type=data) (base64).
    type: raw
  type:
    description:
      - Converts O(value) to this plist type before writing.
      - Without O(type), the YAML type is used as is. Note that C(50) is an integer
        and C(50.0) a float, and both are different from the string C("50").
    type: str
    choices: [string, int, float, bool, date, data, array, dict]
  state:
    description:
      - V(present) sets O(key) to exactly O(value).
      - V(merge) deep-merges O(value) into the current value. Dict keys not given are kept,
        array elements not yet present are appended. Scalars are replaced.
      - V(absent) removes O(key).
    type: str
    choices: [present, merge, absent]
    default: present
  user:
    description:
      - V(currentUser) addresses the preferences of the user the module runs as.
        Do not use become for these, or the preferences of root are changed.
      - V(anyUser) addresses C(/Library/Preferences) and requires become.
    type: str
    choices: [currentUser, anyUser]
    default: currentUser
  host:
    description:
      - V(currentHost) addresses the C(ByHost) preferences of this machine
        (C(defaults -currentHost)).
    type: str
    choices: [anyHost, currentHost]
    default: anyHost
  container:
    description:
      - V(auto) writes preferences of sandboxed applications to the application's container
        (only for O(user=currentUser) and O(host=anyHost)). This also works for an installed
        sandboxed application that was never launched. The container folder is prepared
        and macOS adopts it on the first launch.
      - V(never) always uses C(~/Library/Preferences).
    type: str
    choices: [auto, never]
    default: auto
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
notes:
  - Applications cache their preferences. Restart the application (for example
    C(killall Dock)) for changes to take effect.
  - Writing to the containers of sandboxed applications and some system domains
    requires Full Disk Access for the process that runs Ansible
    (the terminal, or C(sshd-keygen-wrapper) for SSH).
requirements:
  - macOS
  - Python 3.9 or newer on the target
"""

EXAMPLES = r"""
- name: Set a boolean
  kinglouie.macos.macos_pref:
    domain: com.apple.dock
    key: autohide
    value: true

- name: Set several Dock keys at once
  kinglouie.macos.macos_pref:
    domain: com.apple.dock
    state: merge
    value:
      autohide: true
      tilesize: 48
      show-recents: false

- name: Change only the icon size of the Finder icon view
  kinglouie.macos.macos_pref:
    domain: com.apple.finder
    key: FK_StandardViewSettings:IconViewSettings:iconSize
    value: 64.0

- name: Merge into a nested dict
  kinglouie.macos.macos_pref:
    domain: com.apple.finder
    key: FK_StandardViewSettings
    state: merge
    value:
      IconViewSettings:
        iconSize: 64.0
        showItemInfo: true

- name: Screen saver of this machine
  kinglouie.macos.macos_pref:
    domain: com.apple.screensaver
    host: currentHost
    key: idleTime
    value: 300

- name: Preference of a sandboxed app (written to its container)
  kinglouie.macos.macos_pref:
    domain: com.apple.Safari
    key: ShowFullURLInSmartSearchField
    value: true

- name: Set a system-wide preference
  kinglouie.macos.macos_pref:
    domain: com.apple.loginwindow
    user: anyUser
    key: SHOWFULLNAME
    value: true
  become: true

- name: Remove a key
  kinglouie.macos.macos_pref:
    domain: com.apple.dock
    key: persistent-others
    state: absent

- name: Read a value
  kinglouie.macos.macos_pref:
    domain: com.apple.finder
    key: FXPreferredViewStyle
  register: view_style
"""

RETURN = r"""
value:
  description:
    - Value of O(key) after the module ran (or would have run, in check mode).
    - The whole domain if O(key) was omitted while reading.
    - Data is returned base64 encoded, dates as ISO 8601 strings.
  returned: unless O(state=absent)
  type: raw
  sample: {"iconSize": 64.0, "showItemInfo": true}
domain:
  description: Domain actually used, for example the container path of a sandboxed application.
  returned: always
  type: str
  sample: /Users/mh/Library/Containers/com.apple.Safari/Data/Library/Preferences/com.apple.Safari
"""

import copy
import json

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.kinglouie.macos.plugins.module_utils.cfprefs import CFPrefsError, Preferences
from ansible_collections.kinglouie.macos.plugins.module_utils.prefs_tree import (
    MISSING,
    TYPES,
    TreeError,
    cast,
    check_storable,
    deep_merge,
    delete_in,
    format_key,
    get_in,
    set_in,
    split_key,
    strict_equal,
    to_json_safe,
)


def _diff_text(data):
    return json.dumps(to_json_safe(data), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


class PrefRunner:
    def __init__(self, module):
        self.module = module
        p = module.params
        self.state = p["state"]
        self.prefs = Preferences(p["domain"], p["user"], p["host"], p["container"])
        self.parts = split_key(p["key"])
        self.value = p["value"]
        self.type = p["type"]
        self.changed = False
        self.before = {}
        self.after = {}

    def run(self):
        if self.state == "absent":
            return self._absent()
        if self.value is None:
            return self._read()
        value = cast(self.value, self.type)
        check_storable(value)
        if not self.parts:
            if self.state != "merge" or not isinstance(value, dict):
                raise TreeError("key is required unless state=merge is used with a dict value")
            result = {}
            for top_key, top_value in value.items():
                result[top_key] = self._write([top_key], top_value)
            return result
        return self._write(self.parts, value)

    def _tree(self, top_key):
        current = self.prefs.read(top_key)
        return {} if current is None else {top_key: current}

    def _read(self):
        if not self.parts:
            return self.prefs.read_all()
        found = get_in(self._tree(self.parts[0]), self.parts)
        return None if found is MISSING else found

    def _write(self, parts, value):
        tree = self._tree(parts[0])
        old = get_in(tree, parts)
        new = deep_merge(old, value) if self.state == "merge" and old is not MISSING else value
        if old is not MISSING and strict_equal(old, new):
            return new
        set_in(tree, parts, copy.deepcopy(new))
        self._record(parts, old, new)
        if not self.module.check_mode:
            self.prefs.write(parts[0], tree[parts[0]])
        return new

    def _absent(self):
        if not self.parts:
            raise TreeError("key is required for state=absent")
        tree = self._tree(self.parts[0])
        old = get_in(tree, self.parts)
        if delete_in(tree, self.parts):
            self._record(self.parts, old, MISSING)
            if not self.module.check_mode:
                self.prefs.write(self.parts[0], tree.get(self.parts[0]))
        return None

    def _record(self, parts, old, new):
        self.changed = True
        name = format_key(parts)
        if old is not MISSING:
            self.before[name] = old
        if new is not MISSING:
            self.after[name] = new


def main():
    module = AnsibleModule(
        argument_spec=dict(
            domain=dict(type="str", default="NSGlobalDomain"),
            key=dict(type="raw", no_log=False),
            value=dict(type="raw"),
            type=dict(type="str", choices=list(TYPES)),
            state=dict(type="str", default="present", choices=["present", "merge", "absent"]),
            user=dict(type="str", default="currentUser", choices=["currentUser", "anyUser"]),
            host=dict(type="str", default="anyHost", choices=["anyHost", "currentHost"]),
            container=dict(type="str", default="auto", choices=["auto", "never"]),
        ),
        supports_check_mode=True,
    )

    try:
        runner = PrefRunner(module)
        value = runner.run()
    except (CFPrefsError, TreeError) as e:
        module.fail_json(msg=str(e))

    result = dict(changed=runner.changed, domain=runner.prefs.resolved_name)
    if module.params["state"] != "absent":
        result["value"] = to_json_safe(value)
    if module._diff and runner.changed:
        result["diff"] = dict(
            before_header="%s (before)" % runner.prefs.resolved_name,
            after_header="%s (after)" % runner.prefs.resolved_name,
            before=_diff_text(runner.before),
            after=_diff_text(runner.after),
        )
    module.exit_json(**result)


if __name__ == "__main__":
    main()
