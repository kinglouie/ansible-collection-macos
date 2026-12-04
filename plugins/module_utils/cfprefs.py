# -*- coding: utf-8 -*-
# Copyright (c) 2018-2026, Matthias Hollerbach (@kinglouie)
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Access to the macOS CFPreferences API through ctypes.

No third-party dependency (no PyObjC): CoreFoundation is loaded with ctypes and
values are converted between CF and Python by serializing them as XML property
lists, which ``plistlib`` reads and writes natively. Every plist type is supported
(dict, array, string, integer, real, boolean, date, data).

Requires Python >= 3.9 (the Python shipped with the Xcode Command Line Tools).
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import plistlib

GLOBAL_DOMAIN_NAMES = ("NSGlobalDomain", "Apple Global Domain", "-g", "-globalDomain")

kCFStringEncodingUTF8 = 0x08000100
kCFPropertyListImmutable = 0
kCFPropertyListXMLFormat_v1_0 = 100

_CF = None


class CFPrefsError(Exception):
    pass


def _lib():
    """Load CoreFoundation lazily, so importing this file does not fail on other platforms."""
    global _CF
    if _CF is not None:
        return _CF
    path = ctypes.util.find_library("CoreFoundation")
    if not path:
        raise CFPrefsError("CoreFoundation not found. This module only works on macOS.")
    cf = ctypes.cdll.LoadLibrary(path)
    ref = ctypes.c_void_p

    def sig(name, restype, *argtypes):
        fn = getattr(cf, name)
        fn.restype = restype
        fn.argtypes = list(argtypes)

    sig("CFRelease", None, ref)
    sig("CFStringCreateWithCString", ref, ref, ctypes.c_char_p, ctypes.c_uint32)
    sig("CFDataCreate", ref, ref, ctypes.c_char_p, ctypes.c_long)
    sig("CFDataGetLength", ctypes.c_long, ref)
    sig("CFDataGetBytePtr", ctypes.c_void_p, ref)
    sig("CFPropertyListCreateData", ref, ref, ref, ctypes.c_long, ctypes.c_ulong, ctypes.POINTER(ref))
    sig("CFPropertyListCreateWithData", ref, ref, ref, ctypes.c_ulong, ctypes.c_void_p, ctypes.POINTER(ref))
    sig("CFPreferencesCopyValue", ref, ref, ref, ref, ref)
    sig("CFPreferencesCopyMultiple", ref, ref, ref, ref, ref)
    sig("CFPreferencesSetValue", None, ref, ref, ref, ref, ref)
    sig("CFPreferencesSynchronize", ctypes.c_bool, ref, ref, ref)
    _CF = cf
    return cf


def _const(name):
    return ctypes.c_void_p.in_dll(_lib(), name).value


class _Ref:
    """Owns a CoreFoundation reference (Create/Copy rule) and releases it on exit."""

    def __init__(self, ref):
        self.ref = ref

    def __enter__(self):
        return self.ref

    def __exit__(self, *exc):
        if self.ref:
            _lib().CFRelease(self.ref)
            self.ref = None


def _cfstring(text):
    ref = _lib().CFStringCreateWithCString(None, text.encode("utf-8"), kCFStringEncodingUTF8)
    if not ref:
        raise CFPrefsError("Could not create CFString from %r" % text)
    return _Ref(ref)


def _release_error(err):
    """Release a CFErrorRef returned through an out parameter, if any."""
    ref = err.value
    if ref is not None:
        _lib().CFRelease(ref)


def cf_to_python(ref):
    """Convert a CF property list object to Python. Returns None for NULL."""
    if not ref:
        return None
    cf = _lib()
    err = ctypes.c_void_p()
    data = cf.CFPropertyListCreateData(None, ref, kCFPropertyListXMLFormat_v1_0, 0, ctypes.byref(err))
    _release_error(err)
    if not data:
        raise CFPrefsError("Could not serialize preference value")
    with _Ref(data):
        raw = ctypes.string_at(cf.CFDataGetBytePtr(data), cf.CFDataGetLength(data))
    return plistlib.loads(raw)


def python_to_cf(value):
    """Convert a Python value to an owned CF property list object."""
    cf = _lib()
    try:
        raw = plistlib.dumps(value, fmt=plistlib.FMT_XML)
    except (TypeError, OverflowError) as e:
        raise CFPrefsError("Value cannot be stored in a property list: %s" % e)
    with _Ref(cf.CFDataCreate(None, raw, len(raw))) as data:
        err = ctypes.c_void_p()
        ref = cf.CFPropertyListCreateWithData(None, data, kCFPropertyListImmutable, None, ctypes.byref(err))
        _release_error(err)
    if not ref:
        raise CFPrefsError("Could not convert value to a property list")
    return _Ref(ref)


def container_preferences_dir(domain, home=None):
    """Preferences directory of a sandboxed app's container, or None if the app has no container."""
    home = home or os.path.expanduser("~")
    path = os.path.join(home, "Library", "Containers", domain, "Data", "Library", "Preferences")
    return path if os.path.isdir(path) else None


def resolve_domain(domain, user="currentUser", host="anyHost", container="auto"):
    """Map a user-facing domain to what CFPreferences expects.

    - NSGlobalDomain and its aliases -> kCFPreferencesAnyApplication (returned as None)
    - ``/path/to/file.plist`` or ``~/...`` -> absolute path without ``.plist``
    - sandboxed apps (e.g. com.apple.Safari) -> path to the plist in the app container.
      Without this, writes land in ~/Library/Preferences, which the app ignores.
      ``defaults`` does the same redirect.
    """
    if domain in GLOBAL_DOMAIN_NAMES:
        return None
    if domain.startswith(("/", "~")):
        path = os.path.expanduser(domain)
        return path[:-len(".plist")] if path.endswith(".plist") else path
    if container == "auto" and user == "currentUser" and host == "anyHost":
        cdir = container_preferences_dir(domain)
        if cdir:
            return os.path.join(cdir, domain)
    return domain


class Preferences:
    """One preference domain for a user/host combination.

    Reads never fall back to other domains (unlike CFPreferencesCopyAppValue),
    so comparisons reflect exactly what is stored in this domain.
    """

    USERS = ("currentUser", "anyUser")
    HOSTS = ("anyHost", "currentHost")

    def __init__(self, domain="NSGlobalDomain", user="currentUser", host="anyHost", container="auto"):
        if user not in self.USERS:
            raise CFPrefsError("user must be one of %s" % ", ".join(self.USERS))
        if host not in self.HOSTS:
            raise CFPrefsError("host must be one of %s" % ", ".join(self.HOSTS))
        self.domain = domain
        self.resolved = resolve_domain(domain, user, host, container)
        self._user = _const("kCFPreferencesCurrentUser" if user == "currentUser" else "kCFPreferencesAnyUser")
        self._host = _const("kCFPreferencesAnyHost" if host == "anyHost" else "kCFPreferencesCurrentHost")

    @property
    def resolved_name(self):
        return "NSGlobalDomain" if self.resolved is None else self.resolved

    def _app(self):
        if self.resolved is None:
            return _Ref(None), _const("kCFPreferencesAnyApplication")
        ref = _cfstring(self.resolved)
        return ref, ref.ref

    def read(self, key):
        """Value of a top-level key, or None if it is not set."""
        owner, app = self._app()
        with owner, _cfstring(key) as k:
            with _Ref(_lib().CFPreferencesCopyValue(k, app, self._user, self._host)) as value:
                return cf_to_python(value)

    def read_all(self):
        """All keys of the domain as a dict."""
        owner, app = self._app()
        with owner:
            with _Ref(_lib().CFPreferencesCopyMultiple(None, app, self._user, self._host)) as value:
                return cf_to_python(value) or {}

    def sync(self):
        """Drop cached values, so the next read sees changes made by other processes."""
        owner, app = self._app()
        with owner:
            _lib().CFPreferencesSynchronize(app, self._user, self._host)

    def write(self, key, value):
        """Set a top-level key. ``None`` removes the key."""
        cf = _lib()
        owner, app = self._app()
        with owner, _cfstring(key) as k:
            # Always remove first: once the process has read the key, CFPreferences silently
            # skips writing a value that is CFEqual to the cached one, e.g. 50 over 50.0 or
            # 1 over true, so a pure type change would never be stored.
            cf.CFPreferencesSetValue(k, None, app, self._user, self._host)
            if value is not None:
                with python_to_cf(value) as v:
                    cf.CFPreferencesSetValue(k, v, app, self._user, self._host)
            if not cf.CFPreferencesSynchronize(app, self._user, self._host):
                raise CFPrefsError(
                    "Could not save preferences for domain %s. anyUser requires root (become), "
                    "protected domains require Full Disk Access." % self.resolved_name
                )
