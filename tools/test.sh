#!/usr/bin/env bash
# Alle Tests der Collection kinglouie.macos.
#
#   tools/test.sh              Unit-Tests, Doku-Check, ansible-lint, ansible-test sanity
#   tools/test.sh --vm         zusätzlich Integrationstests gegen die Test-VM (setzt sie vorher zurück)
#
# Für --vm wird das Playbook-Repo erwartet (Inventory, ansible.cfg, scripts/vm-reset.sh):
#   PLAYBOOK_DIR (Standard: ~/dev/ansible-macos-playbook)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PLAYBOOK_DIR="${PLAYBOOK_DIR:-$HOME/dev/ansible-macos-playbook}"
ANSIBLE_PY="$(dirname "$(readlink -f "$(command -v ansible)")")/python"
export PYTHONWARNINGS=ignore PYTHONDONTWRITEBYTECODE=1 NO_COLOR=1

# ansible-test und Python-Imports brauchen den Pfad ansible_collections/kinglouie/macos.
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
COLL="$WORK/ansible_collections/kinglouie/macos"
mkdir -p "$(dirname "$COLL")"
rsync -a --exclude .git --exclude .ansible --exclude tests/output "$ROOT/" "$COLL/"

step() { printf '\n== %s\n' "$*"; }

step "Unit-Tests"
(cd "$WORK" && "$ANSIBLE_PY" -m unittest discover -s ansible_collections/kinglouie/macos/tests/unit -t . 2>&1 | tail -3)
# (pipefail: ein Fehlschlag von unittest bricht das Skript ab)

step "Doku aktuell"
"$ANSIBLE_PY" "$ROOT/tools/gen_settings_docs.py" --check && echo OK

step "ansible-lint"
if ! out=$(cd "$ROOT" && ansible-lint 2>&1); then
  echo "$out" | grep -v -i cryptography | tail -30; exit 1
fi
echo "$out" | grep -E '^Passed' || echo OK

step "ansible-test sanity"
PYVER="$("$ANSIBLE_PY" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
if ! out=$(cd "$COLL" && git init -q && git add -A && ansible-test sanity --python "$PYVER" \
     --test validate-modules --test pep8 --test pylint --test compile --test import 2>&1); then
  echo "$out" | grep -E '^(ERROR|FATAL)'; exit 1
fi
echo OK

if [[ "${1:-}" == "--vm" ]]; then
  cd "$PLAYBOOK_DIR"
  step "Integration macos_pref (VM)"
  scripts/vm-reset.sh >/dev/null
  ansible-playbook "$ROOT/tests/integration/run.yml" | grep -E 'fatal|assertion:|mh-vm +:'
  step "Integration Role settings (VM)"
  scripts/vm-reset.sh >/dev/null
  "$ROOT/tests/integration/settings.sh"
fi
