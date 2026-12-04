#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026, Matthias Hollerbach (@kinglouie)
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import annotations

DOCUMENTATION = r"""
module: default_apps
short_description: Set the default applications for file types and URL schemes on macOS
version_added: 1.0.0
description:
  - Sets the application that opens a filename extension, a uniform type identifier or a URL scheme.
  - On current macOS versions C(LSSetDefaultRoleHandlerForContentType) (used by C(duti)) reports success
    without changing anything. This module writes the handler list of LaunchServices directly, restarts
    C(lsd) and verifies the result through the LaunchServices API.
  - Applications that are not installed are skipped with a warning.
  - Extensions without a declared type (C(dyn.*) identifiers, e.g. C(jsonc) without an app declaring it)
    are stored by extension. A handler entry for a C(dyn.*) type makes C(lsd) crash on macOS 27, so these
    identifiers are never written and are rejected as keys.
  - No dependency beyond the Python standard library.
author:
  - Matthias Hollerbach (@kinglouie)
options:
  handlers:
    description:
      - Mapping of type to bundle identifier.
      - Keys are filename extensions (C(md)), uniform type identifiers (C(public.html))
        or URL schemes with a trailing colon (C(mailto:)).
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
notes:
  - Changing the handler of C(http:)/C(https:) (default web browser) requires a confirmation by the user
    and is reported as failed if it was not applied.
requirements:
  - macOS
"""

EXAMPLES = r"""
- name: Default applications
  kinglouie.macos.default_apps:
    handlers:
      md: com.microsoft.VSCode
      public.json: com.microsoft.VSCode
      "mailto:": com.apple.mail
"""

RETURN = r"""
handlers:
  description: Resolved handlers, type identifier or scheme to bundle identifier, after the module ran.
  returned: always
  type: dict
not_installed:
  description: Entries skipped because the application is not installed.
  returned: always
  type: list
  elements: str
"""

import ctypes
import ctypes.util
import json
import os
import sys
import time

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.kinglouie.macos.plugins.module_utils.cfprefs import CFPrefsError, Preferences

LS_PLIST = "~/Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure"
kLSRolesAll = 0xFFFFFFFF
UTF8 = 0x08000100


class LaunchServices:
    def __init__(self):
        ref = ctypes.c_void_p
        self.cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
        self.cs = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreServices"))
        for lib, name, restype, args in (
            (self.cf, "CFStringCreateWithCString", ref, [ref, ctypes.c_char_p, ctypes.c_uint32]),
            (self.cf, "CFStringGetCString", ctypes.c_bool, [ref, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]),
            (self.cf, "CFRelease", None, [ref]),
            (self.cf, "CFArrayGetCount", ctypes.c_long, [ref]),
            (self.cs, "UTTypeCreatePreferredIdentifierForTag", ref, [ref, ref, ref]),
            (self.cs, "LSCopyDefaultRoleHandlerForContentType", ref, [ref, ctypes.c_uint32]),
            (self.cs, "LSCopyDefaultHandlerForURLScheme", ref, [ref]),
            (self.cs, "LSCopyApplicationURLsForBundleIdentifier", ref, [ref, ref]),
        ):
            fn = getattr(lib, name)
            fn.restype = restype
            fn.argtypes = args
        self.ext_tag = ctypes.c_void_p.in_dll(self.cs, "kUTTagClassFilenameExtension").value

    def _str(self, text):
        return self.cf.CFStringCreateWithCString(None, text.encode("utf-8"), UTF8)

    def _py(self, ref):
        if not ref:
            return None
        buf = ctypes.create_string_buffer(2048)
        ok = self.cf.CFStringGetCString(ref, buf, len(buf), UTF8)
        self.cf.CFRelease(ref)
        return buf.value.decode("utf-8") if ok else None

    def uti_for_extension(self, ext):
        s = self._str(ext)
        try:
            return self._py(self.cs.UTTypeCreatePreferredIdentifierForTag(self.ext_tag, s, None))
        finally:
            self.cf.CFRelease(s)

    def handler(self, kind, name):
        if kind == "tag":
            kind, name = "type", self.uti_for_extension(name)
        s = self._str(name)
        try:
            if kind == "scheme":
                return self._py(self.cs.LSCopyDefaultHandlerForURLScheme(s))
            return self._py(self.cs.LSCopyDefaultRoleHandlerForContentType(s, kLSRolesAll))
        finally:
            self.cf.CFRelease(s)

    def is_installed(self, bundle_id):
        s = self._str(bundle_id)
        try:
            urls = self.cs.LSCopyApplicationURLsForBundleIdentifier(s, None)
            if not urls:
                return False
            count = self.cf.CFArrayGetCount(urls)
            self.cf.CFRelease(urls)
            return count > 0
        finally:
            self.cf.CFRelease(s)


# The LaunchServices view of a process is cached: verify the result in a fresh process.
VERIFY = """
import ctypes, ctypes.util, json, sys
cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
cs = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreServices"))
r = ctypes.c_void_p
cf.CFStringCreateWithCString.restype = r
cf.CFStringCreateWithCString.argtypes = [r, ctypes.c_char_p, ctypes.c_uint32]
cf.CFStringGetCString.argtypes = [r, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
cs.LSCopyDefaultRoleHandlerForContentType.restype = r
cs.LSCopyDefaultRoleHandlerForContentType.argtypes = [r, ctypes.c_uint32]
cs.LSCopyDefaultHandlerForURLScheme.restype = r
cs.LSCopyDefaultHandlerForURLScheme.argtypes = [r]
out = {}
cs.UTTypeCreatePreferredIdentifierForTag.restype = r
cs.UTTypeCreatePreferredIdentifierForTag.argtypes = [r, r, r]
ext_tag = r.in_dll(cs, "kUTTagClassFilenameExtension").value
for kind, ident in json.loads(sys.argv[1]):
    s = cf.CFStringCreateWithCString(None, ident.encode(), 0x08000100)
    if kind == "tag":
        s = cs.UTTypeCreatePreferredIdentifierForTag(ext_tag, s, None)
    h = cs.LSCopyDefaultHandlerForURLScheme(s) if kind == "scheme" else cs.LSCopyDefaultRoleHandlerForContentType(s, 0xFFFFFFFF)
    buf = ctypes.create_string_buffer(2048)
    out[kind + ":" + ident] = buf.value.decode() if h and cf.CFStringGetCString(h, buf, 2048, 0x08000100) else None
print(json.dumps(out))
"""


def fresh_handlers(module, keys):
    rc, out, err = module.run_command([sys.executable, "-c", VERIFY, json.dumps(keys)])
    if rc != 0:
        module.fail_json(msg="Could not verify default apps: %s" % err)
    return json.loads(out)


def resolve(ls, key):
    """Return (kind, identifier): kind is 'scheme', 'type' or 'tag' (extension without declared type)."""
    key = str(key)
    if key.endswith(":"):
        return "scheme", key[:-1].lower()
    if "." in key.strip("."):
        if key.lower().startswith("dyn."):
            raise ValueError("Dynamic type identifier %s is not allowed, use the filename extension" % key)
        return "type", key
    ext = key.lstrip(".").lower()
    uti = ls.uti_for_extension(ext)
    if not uti:
        raise ValueError("No type identifier found for extension %s" % key)
    if uti.startswith("dyn."):
        return "tag", ext
    return "type", uti


def entry_matches(entry, kind, ident, ls=None):
    if kind == "scheme":
        return str(entry.get("LSHandlerURLScheme", "")).lower() == ident
    if kind == "tag":
        if (str(entry.get("LSHandlerContentTagClass", "")) == "public.filename-extension"
                and str(entry.get("LSHandlerContentTag", "")).lower() == ident):
            return True
        # Also drop a crashing dyn.* entry for this extension (written by older versions of this module).
        return ls is not None and str(entry.get("LSHandlerContentType", "")).lower() == (ls.uti_for_extension(ident) or "").lower()
    return str(entry.get("LSHandlerContentType", "")).lower() == ident.lower()


def new_entry(kind, ident, bundle):
    entry = {"LSHandlerRoleAll": bundle.lower(), "LSHandlerPreferredVersions": {"LSHandlerRoleAll": "-"}}
    if kind == "scheme":
        entry["LSHandlerURLScheme"] = ident
    elif kind == "tag":
        entry["LSHandlerContentTag"] = ident
        entry["LSHandlerContentTagClass"] = "public.filename-extension"
    else:
        entry["LSHandlerContentType"] = ident
    return entry


def main():
    module = AnsibleModule(argument_spec=dict(handlers=dict(type="dict", required=True)), supports_check_mode=True)
    try:
        ls = LaunchServices()
        wanted, not_installed, before, after = {}, [], {}, {}
        for key, bundle in module.params["handlers"].items():
            kind, ident = resolve(ls, key)
            bundle = str(bundle)
            if not ls.is_installed(bundle):
                not_installed.append("%s -> %s" % (key, bundle))
                module.warn("Default app for %s skipped, application %s is not installed" % (key, bundle))
                continue
            current = ls.handler(kind, ident)
            if (current or "").lower() != bundle.lower():
                wanted[(kind, ident)] = bundle
                before[str(key)] = current
                after[str(key)] = bundle

        changed = bool(wanted)
        if changed and not module.check_mode:
            prefs = Preferences(os.path.expanduser(LS_PLIST))
            handlers = [h for h in (prefs.read("LSHandlers") or [])
                        if not any(entry_matches(h, k, i, ls) for (k, i) in wanted)]
            for (kind, ident), bundle in wanted.items():
                handlers.append(new_entry(kind, ident, bundle))
            prefs.write("LSHandlers", handlers)
            module.run_command(["/usr/bin/killall", "lsd"])
            pending = dict(wanted)
            for _attempt in range(10):
                time.sleep(0.5)
                current = fresh_handlers(module, list(pending))
                pending = {k: b for k, b in pending.items() if (current["%s:%s" % k] or "").lower() != b.lower()}
                if not pending:
                    break
            if pending:
                module.fail_json(msg="Default apps not applied (confirmation required?): %s"
                                 % ", ".join("%s -> %s" % (i, b) for (_k, i), b in pending.items()))
    except (CFPrefsError, ValueError, OSError) as e:
        module.fail_json(msg=str(e))

    result = dict(changed=changed, handlers={"%s" % i: b for (_k, i), b in wanted.items()}, not_installed=not_installed)
    if changed and module._diff:
        # Compact diff: old and new handler per type (Ansible prints it as is).
        result["diff"] = dict(prepared="Default apps\n" + "".join(
            "  - %s: %s\n  + %s: %s\n" % (k, before[k] or "(none)", k, after[k]) for k in sorted(after)))
    module.exit_json(**result)


if __name__ == "__main__":
    main()
