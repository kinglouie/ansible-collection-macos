# -*- coding: utf-8 -*-
# Copyright (c) 2026, Matthias Hollerbach (@kinglouie)
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import annotations

DOCUMENTATION = r"""
name: settings_plan
short_description: Translate macos_settings into concrete actions using the settings catalog
version_added: 1.0.0
author: Matthias Hollerbach (@kinglouie)
description:
  - Internal helper of the role C(kinglouie.macos.settings).
  - Validates the user's C(macos_settings) against the catalog (unknown names, types)
    and returns the C(macos_pref) calls (bundled per domain) and the entries of all other backends.
options:
  _input:
    description: The C(macos_settings) dict.
    type: dict
    required: true
  catalog:
    description: The settings catalog.
    type: dict
    required: true
  preferences:
    description: The raw C(macos_preferences) list.
    type: list
    elements: dict
    default: []
"""

EXAMPLES = r"""
- name: Build plan
  ansible.builtin.set_fact:
    plan: "{{ macos_settings | kinglouie.macos.settings_plan(catalog, macos_preferences) }}"
"""

RETURN = r"""
_value:
  description: Plan with C(pref_calls) (list of macos_pref arguments plus C(restart)) and C(backends) (backend name -> list of entries).
  type: dict
"""

import copy

from ansible.errors import AnsibleFilterError
from ansible_collections.kinglouie.macos.plugins.module_utils.prefs_tree import (
    TYPES,
    TreeError,
    cast,
    deep_merge,
    split_key,
)

ENTRY_KEYS = {"backend", "description", "type", "domain", "key", "host", "user", "targets", "restart",
              "map", "fields", "fixed", "params", "example", "since", "note"}
TARGET_KEYS = {"domain", "key", "host", "user", "type", "map"}
FIELD_KEYS = {"key", "type", "map", "domain", "host", "user", "description"}
PREF_DEFAULTS = {"host": "anyHost", "user": "currentUser"}
RAW_KEYS = {"domain", "values", "host", "user", "restart", "state", "container"}


def _plain(value):
    """Convert to plain Python types.

    Ansible >= 2.19 passes tagged subclasses of str/int/float/dict/list (data tagging).
    The catalog lookups compare types strictly, so normalize everything first.
    """
    if isinstance(value, dict):
        return {_plain(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, str):
        return str.__str__(value)
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value)
    return value


def _is_entry(node):
    """A catalog leaf is a dict with a 'backend' or 'type' key; anything else is a section."""
    return isinstance(node, dict) and ("backend" in node or "type" in node)


def _as_list(value):
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def _targets(entry, name):
    targets = entry.get("targets")
    if targets is None:
        if "domain" not in entry or "key" not in entry:
            raise AnsibleFilterError("catalog: %s needs domain and key or targets" % name)
        targets = [{k: entry[k] for k in ("domain", "key", "host", "user") if k in entry}]
    result = []
    for t in targets:
        unknown = set(t) - TARGET_KEYS
        if unknown:
            raise AnsibleFilterError("catalog: %s has unknown target keys %s" % (name, sorted(unknown)))
        merged = dict(PREF_DEFAULTS)
        merged.update({k: entry[k] for k in ("host", "user") if k in entry})
        merged.update(t)
        parts = split_key(merged["key"])
        if any(not isinstance(p, str) for p in parts):
            raise AnsibleFilterError("catalog: %s: array indexes are not supported in key paths" % name)
        merged["parts"] = parts
        result.append(merged)
    return result


def _convert(entry, value, name):
    """Cast a user value according to the catalog entry. Raises TreeError."""
    type_name = entry.get("type")
    if type_name == "dict" and "fields" in entry:
        _check_fields(entry, value)
        result = {}
        for field, fval in value.items():
            fdef = entry["fields"][field]
            try:
                result[fdef.get("key", field)] = _convert(fdef, fval, "%s.%s" % (name, field))
            except TreeError as e:
                raise TreeError("field %s: %s" % (field, e))
        result.update(entry.get("fixed", {}))
        return result
    converted = cast(value, type_name) if type_name in TYPES else value
    if "map" in entry:
        mapping = entry["map"]
        lookup = {(type(k), k): v for k, v in mapping.items()}
        key = (type(converted), converted)
        if key not in lookup:
            raise TreeError("allowed values: %s" % ", ".join(repr(k) for k in mapping))
        converted = lookup[key]
    return converted


def _check_fields(entry, value):
    if not isinstance(value, dict):
        raise TreeError("expected a dict with the fields %s" % ", ".join(sorted(entry["fields"])))
    unknown = set(value) - set(entry["fields"])
    if unknown:
        raise TreeError("unknown fields %s, allowed: %s" % (", ".join(sorted(unknown)), ", ".join(sorted(entry["fields"]))))


def _pref_writes(entry, value, name):
    """List of (domain, host, user, key parts, value) a pref entry writes. Raises TreeError."""
    base = dict(PREF_DEFAULTS)
    base.update({k: entry[k] for k in ("domain", "host", "user") if k in entry})

    # Fields with their own top-level keys (entry without key/targets), e.g. hot corners or the menu bar clock.
    if "fields" in entry and "key" not in entry and "targets" not in entry:
        _check_fields(entry, value)
        writes = []
        for field, fval in value.items():
            fdef = entry["fields"][field]
            unknown = set(fdef) - FIELD_KEYS
            if unknown:
                raise AnsibleFilterError("catalog: %s.%s has unknown keys %s" % (name, field, sorted(unknown)))
            try:
                converted = _convert(fdef, fval, "%s.%s" % (name, field))
            except TreeError as e:
                raise TreeError("field %s: %s" % (field, e))
            target = dict(base)
            target.update({k: fdef[k] for k in ("domain", "host", "user") if k in fdef})
            if "domain" not in target:
                raise AnsibleFilterError("catalog: %s needs a domain" % name)
            for key in _as_list(fdef.get("key", field)):
                writes.append((target["domain"], target["host"], target["user"], split_key(key), converted))
        for key, fixed in entry.get("fixed", {}).items():
            writes.append((base["domain"], base["host"], base["user"], split_key(key), fixed))
        return writes

    converted = _convert(entry, value, name)
    writes = []
    for t in _targets(entry, name):
        tval = converted
        if "type" in t or "map" in t:
            tdef = {"type": t.get("type", entry.get("type"))}
            if "map" in t:
                tdef["map"] = t["map"]
            tval = _convert(tdef, value, name)
        writes.append((t["domain"], t["host"], t["user"], t["parts"], tval))
    return writes


def _nest(parts, value):
    for part in reversed(parts):
        value = {part: value}
    return value


def _walk(settings, catalog, path, errors, found):
    for name, value in settings.items():
        full = path + [str(name)]
        dotted = ".".join(full)
        node = catalog.get(name) if isinstance(catalog, dict) else None
        if node is None:
            known = sorted(k for k in catalog) if isinstance(catalog, dict) else []
            errors.append("%s: unknown setting (known here: %s)" % (dotted, ", ".join(known) or "-"))
            continue
        if _is_entry(node):
            found.append((dotted, node, value))
        elif isinstance(value, dict):
            _walk(value, node, full, errors, found)
        else:
            errors.append("%s: is a section, expected a dict of settings (%s)" % (dotted, ", ".join(sorted(node))))


class _Plan:
    def __init__(self):
        self.groups = {}  # (domain, host, user, container) -> call
        self.calls = []
        self.backends = {}
        self.owner = {}  # (domain, host, user, key path) -> setting name, to detect conflicts

    def add_pref(self, domain, host, user, parts, value, restart, source, container="auto", replace=False):
        ident = (domain, host, user, tuple(parts))
        if ident in self.owner:
            raise TreeError("writes the same preference as %s (%s %s)" % (self.owner[ident], domain, ":".join(parts)))
        self.owner[ident] = source
        restart = _as_list(restart)
        if replace:
            self.calls.append(dict(domain=domain, host=host, user=user, container=container, state="present",
                                   key=":".join(parts) if len(parts) > 1 else parts[0], value=value,
                                   restart=restart, sources=[source]))
            return
        gid = (domain, host, user, container)
        if gid not in self.groups:
            call = dict(domain=domain, host=host, user=user, container=container, state="merge",
                        value={}, restart=[], sources=[])
            self.groups[gid] = call
            self.calls.append(call)
        call = self.groups[gid]
        call["value"] = deep_merge(call["value"], _nest(parts, value))
        call["restart"] = sorted(set(call["restart"]) | set(restart))
        call["sources"].append(source)


def settings_plan(settings, catalog, preferences=None):
    settings = _plain(settings or {})
    catalog = _plain(catalog)
    preferences = _plain(preferences or [])
    if not isinstance(settings, dict):
        raise AnsibleFilterError("macos_settings must be a dict")
    if not isinstance(catalog, dict):
        raise AnsibleFilterError("catalog must be a dict")

    errors = []
    found = []
    _walk(settings, catalog, [], errors, found)
    plan = _Plan()

    for name, entry, value in found:
        unknown = set(entry) - ENTRY_KEYS
        if unknown:
            raise AnsibleFilterError("catalog: %s has unknown keys %s" % (name, sorted(unknown)))
        backend = entry.get("backend", "pref")
        try:
            if backend == "pref":
                for domain, host, user, parts, pval in _pref_writes(entry, value, name):
                    plan.add_pref(domain, host, user, parts, copy.deepcopy(pval),
                                  entry.get("restart"), name, replace=isinstance(pval, list))
            else:
                converted = _convert(entry, value, name)
                plan.backends.setdefault(backend, []).append(
                    dict(name=name, value=converted, params=entry.get("params", {}))
                )
        except TreeError as e:
            errors.append("%s: %s" % (name, e))

    if not isinstance(preferences, list):
        errors.append("macos_preferences must be a list")
        preferences = []
    for idx, raw in enumerate(preferences):
        where = "macos_preferences[%d]" % idx
        if not isinstance(raw, dict) or "domain" not in raw or not isinstance(raw.get("values"), dict):
            errors.append("%s: needs domain and a dict values" % where)
            continue
        unknown = set(raw) - RAW_KEYS
        if unknown:
            errors.append("%s: unknown keys %s" % (where, ", ".join(sorted(unknown))))
            continue
        state = raw.get("state", "merge")
        if state not in ("merge", "present"):
            errors.append("%s: state must be merge or present" % where)
            continue
        for key, value in raw["values"].items():
            try:
                plan.add_pref(raw["domain"], raw.get("host", "anyHost"), raw.get("user", "currentUser"), [key], value,
                              raw.get("restart"), "%s %s" % (where, key), container=raw.get("container", "auto"),
                              replace=state == "present")
            except TreeError as e:
                errors.append("%s: %s" % (where, e))

    if errors:
        raise AnsibleFilterError("Invalid macos settings:\n  - " + "\n  - ".join(errors))

    return dict(pref_calls=plan.calls, backends=plan.backends)


def catalog_entries(catalog, path=None):
    """Flatten the catalog to a list of (dotted name, entry) - used for documentation."""
    path = path or []
    result = []
    for name, node in catalog.items():
        full = path + [str(name)]
        if _is_entry(node):
            item = dict(node)
            item["name"] = ".".join(full)
            result.append(item)
        elif isinstance(node, dict):
            result.extend(catalog_entries(node, full))
    return result


def catalog_examples(catalog):
    """Return a settings tree with the example value of every catalog entry (for tests and docs)."""
    result = {}
    for item in catalog_entries(_plain(catalog)):
        if "example" not in item:
            continue
        node = result
        parts = item["name"].split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = item["example"]
    return result


class FilterModule:
    def filters(self):
        return {"settings_plan": settings_plan, "catalog_examples": catalog_examples}
