#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APPROVED_FILE="$REPO_ROOT/tests/approved/sprint1-b001.txt"
BINDING_FILE="$REPO_ROOT/ci/tool-binding.txt"
GATEWAY_PORT="${HORIZON_GATEWAY_PORT:-8643}"
HEALTHZ_URL="https://127.0.0.1:${GATEWAY_PORT}/healthz"

MODE="run"
REPORT_PATH=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --list-cases)
      MODE="list"
      shift
      ;;
    --plan)
      MODE="plan"
      shift
      ;;
    --report)
      [[ $# -ge 2 ]] || { echo "ERROR: --report requires a file path" >&2; exit 2; }
      REPORT_PATH="$2"
      shift 2
      ;;
    *)
      echo "Usage: $(basename "$0") [--list-cases | --plan [--report <file>]]" >&2
      exit 2
      ;;
  esac
done

if [[ ! -f "$APPROVED_FILE" ]]; then
  echo "ERROR: Approved case list missing at $APPROVED_FILE" >&2
  exit 1
fi

if [[ "$MODE" == "list" ]]; then
  grep -v '^[[:space:]]*$' "$APPROVED_FILE"
  exit 0
fi

# Verify independent build vs QA tool binding
if [[ ! -f "$BINDING_FILE" ]]; then
  echo "ERROR: Tool binding record missing at $BINDING_FILE" >&2
  exit 1
fi

BUILD_TOOL="$(grep -E '^[[:space:]]*build_tool=' "$BINDING_FILE" | head -n1 | cut -d= -f2- | tr -d '[:space:]')"
QA_TOOL="$(grep -E '^[[:space:]]*qa_tool=' "$BINDING_FILE" | head -n1 | cut -d= -f2- | tr -d '[:space:]')"

if [[ "$BUILD_TOOL" != "agy" || "$QA_TOOL" != "opencode-worker" || "$BUILD_TOOL" == "$QA_TOOL" ]]; then
  echo "ERROR: Invalid tool binding in $BINDING_FILE (expected build_tool=agy, qa_tool=opencode-worker; got build_tool=$BUILD_TOOL, qa_tool=$QA_TOOL)" >&2
  exit 1
fi

echo "[qa-runner] Tool binding verified: build_tool=${BUILD_TOOL} | qa_tool=${QA_TOOL}"

resolve_adb_bin() {
  local sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
  if [[ -n "$sdk" && -x "$sdk/platform-tools/adb" ]]; then
    echo "$sdk/platform-tools/adb"
    return 0
  fi
  if command -v adb >/dev/null 2>&1; then
    command -v adb
    return 0
  fi
  return 1
}

FAILED_CHECKS=()

# Check 1: Internal APK
INTERNAL_APK_STATUS="MISSING"
INTERNAL_APK_DETAIL="not found under android/app/build/outputs/apk/internal/*.apk"
shopt -s nullglob
INTERNAL_APKS=("$REPO_ROOT"/android/app/build/outputs/apk/internal/*.apk)
if [[ "${#INTERNAL_APKS[@]}" -gt 0 ]]; then
  INTERNAL_APK_STATUS="READY"
  INTERNAL_APK_DETAIL="${INTERNAL_APKS[0]#"$REPO_ROOT"/}"
else
  FAILED_CHECKS+=("internal APK missing ($INTERNAL_APK_DETAIL)")
fi

# Check 2: Debug APK
DEBUG_APK_STATUS="MISSING"
DEBUG_APK_DETAIL="not found under android/app/build/outputs/apk/debug/*.apk"
DEBUG_APKS=("$REPO_ROOT"/android/app/build/outputs/apk/debug/*.apk)
shopt -u nullglob
if [[ "${#DEBUG_APKS[@]}" -gt 0 ]]; then
  DEBUG_APK_STATUS="READY"
  DEBUG_APK_DETAIL="${DEBUG_APKS[0]#"$REPO_ROOT"/}"
else
  FAILED_CHECKS+=("debug APK missing ($DEBUG_APK_DETAIL)")
fi

# Check 3: Gateway /healthz over HTTPS
GATEWAY_STATUS="MISSING"
GATEWAY_DETAIL="unreachable at $HEALTHZ_URL"
HEALTH_RESP="$(curl -sk -m 3 -w '\n%{http_code}' "$HEALTHZ_URL" 2>/dev/null || true)"
HTTP_CODE="$(printf '%s\n' "$HEALTH_RESP" | tail -n1)"
BODY_TEXT="$(printf '%s\n' "$HEALTH_RESP" | sed '$d')"
if [[ "$HTTP_CODE" == "200" && "$BODY_TEXT" == *'"ok"'* ]]; then
  GATEWAY_STATUS="READY"
  GATEWAY_DETAIL="$HEALTHZ_URL (HTTP 200)"
else
  FAILED_CHECKS+=("gateway healthz check failed ($HEALTHZ_URL -> HTTP ${HTTP_CODE:-none})")
fi

# Check 4: >=1 online adb device
ADB_STATUS="MISSING"
ADB_DETAIL="no online adb device"
if ADB_BIN="$(resolve_adb_bin)"; then
  ADB_OUT="$("$ADB_BIN" devices 2>/dev/null || true)"
  DEVICE_COUNT="$(printf '%s\n' "$ADB_OUT" | tail -n +2 | awk '$2 == "device" { count++ } END { print count+0 }')"
  if [[ "$DEVICE_COUNT" -ge 1 ]]; then
    ADB_STATUS="READY"
    ADB_DETAIL="${DEVICE_COUNT} online device(s) via $ADB_BIN"
  else
    FAILED_CHECKS+=("no online Android device attached (adb devices reported 0 in 'device' state)")
  fi
else
  FAILED_CHECKS+=("adb binary not found (check ANDROID_HOME/platform-tools/adb or PATH)")
fi

write_plan_report() {
  local out_file="$1"
  mkdir -p "$(dirname "$out_file")"
  local ts
  ts="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
  local overall="READY"
  [[ "${#FAILED_CHECKS[@]}" -gt 0 ]] && overall="NOT_READY"

  {
    echo "# Hermes Horizon — Sprint 1 QA Execution Plan"
    echo ""
    echo "- **Timestamp (UTC)**: \`${ts}\`"
    echo "- **Tool Binding**: \`build_tool=${BUILD_TOOL}\`, \`qa_tool=${QA_TOOL}\`"
    echo "- **Environment Status**: \`${overall}\`"
    echo ""
    echo "## Readiness Checks"
    echo ""
    echo "| Check | Status | Detail |"
    echo "| --- | --- | --- |"
    echo "| Internal APK | \`${INTERNAL_APK_STATUS}\` | ${INTERNAL_APK_DETAIL} |"
    echo "| Debug APK | \`${DEBUG_APK_STATUS}\` | ${DEBUG_APK_DETAIL} |"
    echo "| Mac Gateway (\`/healthz\`) | \`${GATEWAY_STATUS}\` | ${GATEWAY_DETAIL} |"
    echo "| Attached ADB Device(s) | \`${ADB_STATUS}\` | ${ADB_DETAIL} |"
    echo ""
    echo "## Approved Contract Cases (14)"
    echo ""
    while IFS= read -r cid; do
      [[ -z "$cid" ]] && continue
      echo "- \`${cid}\` — **PENDING**"
    done < "$APPROVED_FILE"
  } > "$out_file"
}

if [[ "$MODE" == "plan" ]]; then
  TARGET_REPORT="${REPORT_PATH:-$REPO_ROOT/build/qa-plan.md}"
  write_plan_report "$TARGET_REPORT"
  echo "[qa-runner] Wrote QA plan report to $TARGET_REPORT"
  if [[ "${#FAILED_CHECKS[@]}" -gt 0 ]]; then
    echo "[qa-runner] Environment NOT READY:" >&2
    for reason in "${FAILED_CHECKS[@]}"; do
      echo "  - $reason" >&2
    done
    exit 1
  fi
  echo "[qa-runner] Environment READY for all 14 approved Sprint 1 contract cases."
  exit 0
fi

# Default mode: execute immutable contract suite via pytest
if [[ "${#FAILED_CHECKS[@]}" -gt 0 ]]; then
  echo "[qa-runner] Refusing to start QA run — environment prerequisites missing:" >&2
  for reason in "${FAILED_CHECKS[@]}"; do
    echo "  - $reason" >&2
  done
  exit 1
fi

PYTHON_BIN="$REPO_ROOT/.venv/bin/python"
if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "ERROR: Python virtualenv missing at $PYTHON_BIN" >&2
  exit 1
fi

mkdir -p "$REPO_ROOT/build"
JUNIT_REPORT="$REPO_ROOT/build/qa-report.xml"

set +e
"$PYTHON_BIN" -m pytest -q "$REPO_ROOT/tests/contract" --junitxml="$JUNIT_REPORT"
PYTEST_RC=$?
set -e

echo "[qa-runner] JUnit XML report: $JUNIT_REPORT (exit code: $PYTEST_RC)"
exit "$PYTEST_RC"
