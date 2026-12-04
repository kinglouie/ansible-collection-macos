# -*- coding: utf-8 -*-
# Copyright (c) 2018-2026, Matthias Hollerbach (@kinglouie)
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Pure-Python helpers for nested preference values (no macOS dependency)."""

from __future__ import annotations

import base64
import binascii
import copy
import datetime
import json


class TreeError(Exception):
    pass


class _Missing:
    def __repr__(self):
        return "MISSING"

    def __bool__(self):
        return False


MISSING = _Missing()

TYPES = ("string", "int", "float", "bool", "date", "data", "array", "dict")
_TRUE = ("1", "true", "yes", "on")
_FALSE = ("0", "false", "no", "off")


# --------------------------------------------------------------------------- key paths

def split_key(key):
    """Turn ``"a:b:0"`` or ``["a", "b", 0]`` into a list of path elements.

    In string form ``:`` separates levels. Use the list form if a key name contains a colon.
    """
    if key is None:
        return []
    if isinstance(key, str):
        parts = key.split(":")
    elif isinstance(key, (list, tuple)):
        parts = list(key)
    else:
        raise TreeError("key must be a string or a list, got %s" % type(key).__name__)
    if not parts or not isinstance(parts[0], str) or parts[0] == "":
        raise TreeError("The first element of key must be a non-empty string")
    for p in parts:
        if isinstance(p, bool) or not isinstance(p, (str, int)):
            raise TreeError("key elements must be strings or integers, got %r" % (p,))
    return parts


def format_key(parts):
    return ":".join(str(p) for p in parts)


def _index(part):
    if isinstance(part, int) and not isinstance(part, bool):
        return part
    if isinstance(part, str) and part.isdigit():
        return int(part)
    return None


def get_in(tree, parts):
    """Value at ``parts`` or MISSING."""
    node = tree
    for part in parts:
        if isinstance(node, dict):
            key = part if isinstance(part, str) else str(part)
            if key not in node:
                return MISSING
            node = node[key]
        elif isinstance(node, list):
            idx = _index(part)
            if idx is None or idx >= len(node):
                return MISSING
            node = node[idx]
        else:
            return MISSING
    return node


def set_in(tree, parts, value):
    """Set ``value`` at ``parts`` in place. Missing intermediate levels are created as dicts.

    In arrays an index may address an existing element or ``len(array)`` (append).
    """
    node = tree
    for depth, part in enumerate(parts):
        last = depth == len(parts) - 1
        if isinstance(node, dict):
            key = part if isinstance(part, str) else str(part)
            if last:
                node[key] = value
                return
            if key not in node:
                node[key] = {}
            node = node[key]
        elif isinstance(node, list):
            idx = _index(part)
            if idx is None:
                raise TreeError("%s is an array, %r is not an index" % (format_key(parts[:depth]), part))
            if idx > len(node):
                raise TreeError("Index %d out of range at %s (length %d)" % (idx, format_key(parts[:depth]), len(node)))
            if last:
                if idx == len(node):
                    node.append(value)
                else:
                    node[idx] = value
                return
            if idx == len(node):
                node.append({})
            node = node[idx]
        else:
            raise TreeError("Cannot descend into %s: it is a %s, not a dict or array"
                            % (format_key(parts[:depth]), type(node).__name__))


def delete_in(tree, parts):
    """Remove the element at ``parts`` in place. Returns True if something was removed."""
    parent = get_in(tree, parts[:-1]) if len(parts) > 1 else tree
    last = parts[-1]
    if isinstance(parent, dict):
        key = last if isinstance(last, str) else str(last)
        if key in parent:
            del parent[key]
            return True
    elif isinstance(parent, list):
        idx = _index(last)
        if idx is not None and idx < len(parent):
            parent.pop(idx)
            return True
    return False


# --------------------------------------------------------------------------- compare / merge

def strict_equal(a, b):
    """Equality that also compares types: True != 1, 1 != 1.0, "1" != 1."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(strict_equal(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(strict_equal(x, y) for x, y in zip(a, b))
    return a == b


def deep_merge(base, incoming):
    """Merge ``incoming`` into a copy of ``base``.

    dict + dict: recursive, keys not given in ``incoming`` are kept.
    array + array: elements of ``incoming`` that are not yet present are appended.
    Otherwise ``incoming`` replaces ``base``.
    """
    if isinstance(base, dict) and isinstance(incoming, dict):
        result = copy.deepcopy(base)
        for key, val in incoming.items():
            result[key] = deep_merge(result[key], val) if key in result else copy.deepcopy(val)
        return result
    if isinstance(base, list) and isinstance(incoming, list):
        result = copy.deepcopy(base)
        for item in incoming:
            if not any(strict_equal(item, existing) for existing in result):
                result.append(copy.deepcopy(item))
        return result
    return copy.deepcopy(incoming)


# --------------------------------------------------------------------------- types

def parse_date(value):
    if isinstance(value, datetime.datetime):
        dt = value
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.datetime.fromisoformat(text)
        except ValueError:
            raise TreeError("Invalid date %r, expected ISO 8601 like 2026-12-04T10:00:00Z" % value)
    else:
        raise TreeError("Cannot convert %r to a date" % (value,))
    # plistlib stores naive datetimes as UTC.
    if dt.tzinfo is not None:
        dt = dt.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return dt


def cast(value, type_name):
    """Convert ``value`` to the plist type ``type_name`` (see TYPES)."""
    if type_name is None:
        return value
    if type_name == "string":
        if isinstance(value, (dict, list)):
            raise TreeError("Cannot convert %s to string" % type(value).__name__)
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)
    if type_name == "bool":
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
        raise TreeError("Cannot convert %r to bool" % (value,))
    if type_name in ("int", "float"):
        if isinstance(value, (bool, dict, list)):
            raise TreeError("Cannot convert %r to %s" % (value, type_name))
        try:
            if type_name == "float":
                return float(value)
            if isinstance(value, float):
                if not value.is_integer():
                    raise ValueError
                return int(value)
            return int(str(value).strip())
        except ValueError:
            raise TreeError("Cannot convert %r to %s" % (value, type_name))
    if type_name == "date":
        return parse_date(value)
    if type_name == "data":
        if isinstance(value, bytes):
            return value
        if not isinstance(value, str):
            raise TreeError("data must be given as a base64 string")
        try:
            return base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError):
            raise TreeError("data must be given as a base64 string")
    if type_name == "array":
        if not isinstance(value, list):
            raise TreeError("Expected a list for type array, got %s" % type(value).__name__)
        return value
    if type_name == "dict":
        if not isinstance(value, dict):
            raise TreeError("Expected a dict for type dict, got %s" % type(value).__name__)
        return value
    raise TreeError("Unknown type %r, expected one of %s" % (type_name, ", ".join(TYPES)))


def check_storable(value, path="value"):
    """Raise TreeError for values a property list cannot hold (None, other types, non-string dict keys)."""
    if value is None:
        raise TreeError("%s: null cannot be stored in a preference. Use state=absent to remove a key." % path)
    if isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str):
                raise TreeError("%s: dict keys must be strings, got %r" % (path, k))
            check_storable(v, "%s.%s" % (path, k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            check_storable(v, "%s[%d]" % (path, i))
    elif not isinstance(value, (str, bool, int, float, bytes, datetime.datetime)):
        raise TreeError("%s: unsupported type %s" % (path, type(value).__name__))


def to_json_safe(value):
    """Convert to JSON-serializable data for module results (bytes -> base64, date -> ISO 8601)."""
    if isinstance(value, dict):
        return {k: to_json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [to_json_safe(v) for v in value]
    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii")
    if isinstance(value, datetime.datetime):
        return value.isoformat() + "Z"
    if value is MISSING:
        return None
    return value


def _flatten(data, prefix, out):
    for key, value in data.items():
        path = prefix + [key]
        if isinstance(value, dict) and value:
            _flatten(value, path, out)
        else:
            out[format_key(path)] = value
    return out


def diff_lines(before, after):
    """Changed values as '- path: old' / '+ path: new' lines. Nested dicts are flattened to key paths."""
    old_flat, new_flat = _flatten(before, [], {}), _flatten(after, [], {})
    lines = []
    for path in sorted(set(old_flat) | set(new_flat)):
        old, new = old_flat.get(path, MISSING), new_flat.get(path, MISSING)
        if old is not MISSING and new is not MISSING and strict_equal(old, new):
            continue
        for sign, value in (("-", old), ("+", new)):
            if value is not MISSING:
                lines.append("%s %s: %s" % (sign, path, json.dumps(to_json_safe(value), ensure_ascii=False, sort_keys=True)))
    return lines
