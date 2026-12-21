#!/usr/bin/env bash
set -euo pipefail

usage() {
  echo "Usage: $(basename "$0") --staged | --diff <ref> (guards immutable tests/ directory)" >&2
  exit 2
}

[[ $# -ge 1 ]] || usage

MODE="$1"
CHANGED=""

case "$MODE" in
  --staged)
    [[ $# -eq 1 ]] || usage
    CHANGED="$(git diff --cached --name-only || true)"
    ;;
  --diff)
    [[ $# -eq 2 ]] || usage
    BASE_REF="$2"
    CHANGED="$(git diff --name-only "${BASE_REF}...HEAD" || true)"
    ;;
  *)
    usage
    ;;
esac

TOUCHED_TESTS="$(printf '%s\n' "$CHANGED" | grep -E '^tests/' || true)"

if [[ -n "$TOUCHED_TESTS" ]]; then
  if [[ "${ALLOW_OWNER_TEST_EDIT:-0}" == "1" ]]; then
    echo "WARN: ALLOW_OWNER_TEST_EDIT=1 set; permitting owner edit under immutable tests/:" >&2
    printf '  %s\n' $TOUCHED_TESTS >&2
    exit 0
  fi
  echo "ERROR: tests/ is immutable in the build pipeline. Refusing modification to:" >&2
  while IFS= read -r f; do
    [[ -n "$f" ]] && echo "  - $f" >&2
  done <<< "$TOUCHED_TESTS"
  exit 1
fi

exit 0
