# Changelog

## 0.1.0 (unreleased)

- New module `macos_pref`: read, write and delete macOS preferences via the CFPreferences API (ctypes, no PyObjC),
  nested key paths, deep merge, sandboxed app containers, check and diff mode.
- Role `settings` (imported from `kinglouie/ansible-role-macos`, redesigned): catalog of named settings,
  only given settings are applied, raw preferences via `macos_preferences`, backend `scutil` (hostname).
- Filter `settings_plan` (internal helper of the role).
