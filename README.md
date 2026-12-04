# kinglouie.macos

Ansible Collection for configuring macOS (target: macOS 27 "Golden Gate").

> Successor of [kinglouie/ansible-role-macos](https://github.com/kinglouie/ansible-role-macos).

## Contents

| Name | Type | Description |
|------|------|-------------|
| `kinglouie.macos.macos_pref` | module | Read/write/delete macOS preferences via the CFPreferences API, including nested values and deep merge |
| `kinglouie.macos.dock_items` | module | Set the apps, folders and spacers in the Dock (no `dockutil` needed) |
| `kinglouie.macos.default_apps` | module | Set default applications for file types and URL schemes (no `duti` needed, works on macOS 27) |
| `kinglouie.macos.input_sources` | module | Enable and select keyboard input sources (layouts), takes effect immediately |
| `kinglouie.macos.settings` | role | Named macOS settings from a documented catalog, only the given settings are applied |

## Requirements

- ansible-core >= 2.17
- Target: macOS with Python >= 3.9 (`/usr/bin/python3` from the Xcode Command Line Tools is sufficient).
  No further Python packages are needed (no PyObjC).

## Installation

```yaml
# requirements.yml
collections:
  - name: https://github.com/kinglouie/ansible-collection-macos.git
    type: git
    version: main
```

```bash
ansible-galaxy collection install -r requirements.yml
```

## macos_pref

```yaml
- name: Dock settings
  kinglouie.macos.macos_pref:
    domain: com.apple.dock
    state: merge
    value:
      autohide: true
      tilesize: 48
      show-recents: false

- name: Only change the Finder icon size, keep all other view settings
  kinglouie.macos.macos_pref:
    domain: com.apple.finder
    key: FK_StandardViewSettings:IconViewSettings:iconSize
    value: 64.0
```

Full documentation: `ansible-doc kinglouie.macos.macos_pref`.

Notable behavior:

- **Typed comparison**: `50`, `50.0`, `"50"` and `true`/`1` are different values. Changing only the type is detected and stored.
- **Sandboxed apps** (Safari, Mail, ...): preferences are written to the app container automatically (`container: auto`), like `defaults` does.
- **Full Disk Access** is required for containers and some system domains: for the terminal when running locally, for `sshd-keygen-wrapper` when running over SSH.
- Preferences of the logged-in user must be set **without** `become`. `user: anyUser` (`/Library/Preferences`) requires `become`.

## Development

Tests run against a UTM VM, see the playbook repository [ansible-macos-playbook](https://github.com/kinglouie/ansible-macos-playbook).

```bash
# Unit tests (on any Mac, from a directory that contains ansible_collections/kinglouie/macos)
PYTHONPATH=<path containing ansible_collections> python3 -m unittest discover -s tests/unit -t .

# Integration tests against the test VM (from the playbook repository)
scripts/vm-reset.sh && ansible-playbook ~/dev/ansible-collection-macos/tests/integration/run.yml

# Sanity (ansible-test needs the path ansible_collections/kinglouie/macos)
ansible-test sanity --test validate-modules --test pep8 --test pylint --test compile --test import
```

## License

GPL-3.0-or-later. The role `settings` was originally released under the MIT license (see `roles/settings/LICENCE`).
`macos_pref` is based on work by Etienne Desautels (@etienned) and Matthias Hollerbach
([ansible/ansible#35683](https://github.com/ansible/ansible/pull/35683)).
