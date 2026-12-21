#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -f "$REPO_ROOT/.horizon-dev/env.sh" ]]; then
  # shellcheck disable=SC1091
  source "$REPO_ROOT/.horizon-dev/env.sh"
fi

OVERALL_RC=0

run_step() {
  local label="$1"
  shift
  echo "=== [RUN]  $label ==="
  if "$@"; then
    echo "=== [PASS] $label ==="
  else
    echo "=== [FAIL] $label ===" >&2
    OVERALL_RC=1
  fi
}

run_step "Privacy static boundary check" bash "$REPO_ROOT/scripts/check-privacy-static.sh"
run_step "DC-1 theme token hardcode gate" bash "$REPO_ROOT/scripts/check-theme-tokens.sh" --check

run_gradle_checks() {
  (
    cd "$REPO_ROOT/android"
    ./gradlew ktlintCheck detekt compileDebugKotlin compileInternalKotlin
  )
}

run_step "Android ktlint, detekt & Kotlin compilation (debug + internal)" run_gradle_checks

if [[ "$OVERALL_RC" -ne 0 ]]; then
  echo "Static checks suite FAILED." >&2
  exit "$OVERALL_RC"
fi

echo "All static checks PASSED."
exit 0
