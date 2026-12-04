#!/usr/bin/env bash
# Integrationstests der Role kinglouie.macos.settings gegen die Test-VM.
# Aus dem Playbook-Repo ausführen:  ~/dev/ansible-collection-macos/tests/integration/settings.sh
set -euo pipefail
T="$(cd "$(dirname "$0")" && pwd)/targets/settings"
export PYTHONWARNINGS=ignore
fail() { echo "FAIL: $*" >&2; exit 1; }
recap() { grep -E '^mh-vm +:' <<<"$1"; }
changed() { recap "$1" | sed -E 's/.*changed=([0-9]+).*/\1/'; }

echo "== 1. Erstlauf"
ansible-playbook "$T/prepare.yml" >/dev/null
out=$(ansible-playbook "$T/apply.yml" -e @"$T/vars_apply.yml") || { echo "$out"; fail "Erstlauf"; }
recap "$out"; [[ $(changed "$out") -gt 0 ]] || fail "Erstlauf ohne Änderungen"

echo "== 2. Werte prüfen"
ansible-playbook "$T/verify.yml" >/dev/null || { ansible-playbook "$T/verify.yml" | tail -30; fail "Verify"; }

echo "== 3. Zweitlauf (idempotent)"
out=$(ansible-playbook "$T/apply.yml" -e @"$T/vars_apply.yml") || { echo "$out"; fail "Zweitlauf"; }
recap "$out"; [[ $(changed "$out") -eq 0 ]] || { echo "$out" | grep -B2 -A8 'changed:'; fail "Zweitlauf nicht idempotent"; }

echo "== 4. Check-Mode mit anderen Werten"
out=$(ansible-playbook "$T/apply.yml" -e @"$T/vars_check.yml" --check --diff) || { echo "$out"; fail "Check-Mode"; }
recap "$out"; [[ $(changed "$out") -gt 0 ]] || fail "Check-Mode meldet keine Änderungen"
ansible-playbook "$T/verify.yml" >/dev/null || fail "Check-Mode hat Werte verändert"

echo "== 5. Ungültige Settings brechen vor Änderungen ab"
out=$(ansible-playbook "$T/apply.yml" -e '{"macos_settings": {"dock": {"autohid": true}}}' 2>&1) && fail "Ungültiges Setting nicht erkannt"
grep -q "dock.autohid: unknown setting" <<<"$out" || { echo "$out" | tail -20; fail "Fehlermeldung fehlt"; }
recap "$out"

echo "ALLE TESTS BESTANDEN"
