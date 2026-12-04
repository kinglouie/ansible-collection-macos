#!/usr/bin/env bash
# Integration tests of the role kinglouie.macos.settings against the test VM.
# Run from the playbook repository:  ~/dev/ansible-collection-macos/tests/integration/settings.sh
set -euo pipefail
T="$(cd "$(dirname "$0")" && pwd)/targets/settings"
export PYTHONWARNINGS=ignore
fail() { echo "FAIL: $*" >&2; exit 1; }
recap() { grep -E '^mh-vm +:' <<<"$1"; }
changed() { recap "$1" | sed -E 's/.*changed=([0-9]+).*/\1/'; }

echo "== 1. First run"
ansible-playbook "$T/prepare.yml" >/dev/null
out=$(ansible-playbook "$T/apply.yml" -e @"$T/vars_apply.yml") || { echo "$out"; fail "First run"; }
recap "$out"; [[ $(changed "$out") -gt 0 ]] || fail "First run made no changes"

echo "== 2. Verify values"
ansible-playbook "$T/verify.yml" >/dev/null || { ansible-playbook "$T/verify.yml" | tail -30; fail "Verify"; }

echo "== 3. Second run (idempotent)"
out=$(ansible-playbook "$T/apply.yml" -e @"$T/vars_apply.yml") || { echo "$out"; fail "Second run"; }
recap "$out"; [[ $(changed "$out") -eq 0 ]] || { echo "$out" | grep -B2 -A8 'changed:'; fail "Second run is not idempotent"; }

echo "== 4. Check mode with different values"
out=$(ansible-playbook "$T/apply.yml" -e @"$T/vars_check.yml" --check --diff) || { echo "$out"; fail "Check mode"; }
recap "$out"; [[ $(changed "$out") -gt 0 ]] || fail "Check mode reports no changes"
ansible-playbook "$T/verify.yml" >/dev/null || fail "Check mode changed values"

echo "== 5. Invalid settings abort before any change"
out=$(ansible-playbook "$T/apply.yml" -e '{"macos_settings": {"dock": {"autohid": true}}}' 2>&1) && fail "Invalid setting not detected"
grep -q "dock.autohid: unknown setting" <<<"$out" || { echo "$out" | tail -20; fail "Error message missing"; }
recap "$out"

echo "== 6. All catalog examples"
out=$(ansible-playbook "$T/examples.yml" 2>&1) || { echo "$out" | grep -E -A12 '^(fatal|failed):' | grep -v -i duplicate | tail -60; fail "Examples run"; }
recap "$out"; [[ $(changed "$out") -gt 0 ]] || fail "Examples run made no changes"
echo "$out" | grep -E '\[WARNING\]|not supported' || true

echo "== 7. All catalog examples, second run (idempotent)"
out=$(ansible-playbook "$T/examples.yml" --diff 2>&1) || { echo "$out" | tail -30; fail "Examples second run"; }
recap "$out"; [[ $(changed "$out") -eq 0 ]] || { echo "$out" | grep -B2 -A20 '^changed:'; fail "Examples are not idempotent"; }

echo "== 8. All catalog examples, check mode"
out=$(ansible-playbook "$T/examples.yml" --check 2>&1) || { echo "$out" | tail -30; fail "Examples check mode"; }
recap "$out"; [[ $(changed "$out") -eq 0 ]] || { echo "$out" | grep -B2 -A20 '^changed:'; fail "Check mode reports changes"; }

echo "ALL TESTS PASSED"
