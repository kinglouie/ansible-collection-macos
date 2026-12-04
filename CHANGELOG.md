# Changelog

## 0.1.0 (unreleased)

- New module `macos_pref`: read, write and delete macOS preferences via the CFPreferences API (ctypes, no PyObjC),
  sandboxed apps are written to their container even before the first launch,
  nested key paths, deep merge, sandboxed app containers, check mode and a compact diff (changed key paths only).
- Role `settings` (imported from `kinglouie/ansible-role-macos`, redesigned): catalog of named settings,
  only given settings are applied, raw preferences via `macos_preferences`, backend `scutil` (hostname).
- Role `settings`: catalog of 137 settings for macOS 27 (appearance, windows, desktop, spaces, hot corners, Dock,
  Finder, keyboard, text, trackpad, mouse, screenshots, screen saver, menu bar, sound, power, system, default apps
  and apps), backends `pmset`, `nvram`, `chflags`, `systemsetup`, `dock_items`, `default_apps` and `input_sources`.
- New module `dock_items`: set the items of the Dock, verified against Dock restarts.
- New module `default_apps`: set default applications via the LaunchServices handler list.
- New module `input_sources`: enable and select keyboard input sources via the Text Input Sources API.
- Filters `settings_plan` and `catalog_examples` (internal helpers of the role and its tests).
