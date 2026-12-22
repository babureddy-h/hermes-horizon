#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FINDINGS=0

report_finding() {
  echo "[PRIVACY-FAIL] $*" >&2
  FINDINGS=$((FINDINGS + 1))
}

# 1. Forbidden permissions across AndroidManifest.xml files
if [[ -d "$REPO_ROOT/android" ]]; then
  while IFS= read -r -d '' manifest; do
    HITS="$(grep -nE 'BIND_ACCESSIBILITY_SERVICE|SYSTEM_ALERT_WINDOW|READ_LOGS|REQUEST_INSTALL_PACKAGES' "$manifest" || true)"
    if [[ -n "$HITS" ]]; then
      report_finding "Forbidden permission in $manifest:"
      echo "$HITS" >&2
    fi

    BACKUP_HITS="$(grep -nE 'allowBackup[[:space:]]*=[[:space:]]*"true"' "$manifest" || true)"
    if [[ -n "$BACKUP_HITS" ]]; then
      report_finding "allowBackup=\"true\" in $manifest:"
      echo "$BACKUP_HITS" >&2
    fi
  done < <(find "$REPO_ROOT/android" -type f -name "AndroidManifest.xml" -not -path "*/build/*" -not -path "*/.gradle/*" -print0)

  # 2. Forbidden analytics / crash / third-party tracking terms in android/ source & build files
  SDK_HITS="$(grep -rnEi 'google-analytics|firebase|fabric|crashlytics|sentry|appsflyer|mixpanel|umeng|flurry|telemetry' \
    "$REPO_ROOT/android" \
    --exclude-dir="build" \
    --exclude-dir=".gradle" \
    --exclude-dir=".kotlin" \
    --exclude-dir="wrapper" \
    --exclude="*.md" \
    --exclude="*.jar" \
    --exclude="gradlew" \
    --exclude="gradlew.bat" || true)"
  if [[ -n "$SDK_HITS" ]]; then
    report_finding "Forbidden analytics/tracking SDK term found in android/:"
    echo "$SDK_HITS" >&2
  fi
fi

# 3. Plaintext secrets & private keys across repository
KEY_HEADER_HITS="$(grep -rnE 'BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY' "$REPO_ROOT" \
  --exclude-dir=".git" \
  --exclude-dir=".venv*" \
  --exclude-dir=".horizon-dev" \
  --exclude-dir="certs" \
  --exclude-dir="build" \
  --exclude-dir=".gradle" \
  --exclude-dir="tests" \
  --exclude="check-privacy-static.sh" \
  --exclude="setup_dev_test_env.sh" \
  --exclude="*.md" || true)"
if [[ -n "$KEY_HEADER_HITS" ]]; then
  report_finding "Private key material detected in repository:"
  echo "$KEY_HEADER_HITS" >&2
fi

RAW_SECRET_CANDIDATES="$(grep -rnEi '(api_key|apikey|secret|password|token)[[:space:]]*[:=][[:space:]]*["'\'']?[A-Za-z0-9+/=._-]{8,}' "$REPO_ROOT" \
  --exclude-dir=".git" \
  --exclude-dir=".venv*" \
  --exclude-dir=".horizon-dev" \
  --exclude-dir="certs" \
  --exclude-dir="build" \
  --exclude-dir=".gradle" \
  --exclude-dir=".kotlin" \
  --exclude-dir="tests" \
  --exclude="*.md" \
  --exclude="*.example" \
  --exclude="*.tpl" \
  --exclude="check-privacy-static.sh" \
  --exclude="setup_dev_test_env.sh" || true)"

if [[ -n "$RAW_SECRET_CANDIDATES" ]]; then
  FILTERED_SECRETS="$(printf '%s\n' "$RAW_SECRET_CANDIDATES" \
    | grep -vEi '(keychain|placeholder|example|<your_|os\.environ|getenv|\$\{?[A-Za-z_]|tokenMap|TokenDumper|DuskToken|theme-tokens)' || true)"
  if [[ -n "$FILTERED_SECRETS" ]]; then
    report_finding "Potential plaintext secret assignment detected:"
    echo "$FILTERED_SECRETS" >&2
  fi
fi

# 4. Mesh boundary: gateway entry point must use the private bind policy.
GATEWAY_SOURCE="$REPO_ROOT/gateway/horizon_gateway"
if ! grep -qE '^HOST[[:space:]]*=[[:space:]]*resolve_bind_host\(' "$GATEWAY_SOURCE/main.py"; then
  report_finding "Mesh boundary: gateway HOST must use resolve_bind_host."
fi

if grep -nE '(^|[^0-9.])0\.0\.0\.0([^0-9.]|$)' "$GATEWAY_SOURCE"/*.py >&2; then
  report_finding "Mesh boundary: wildcard IPv4 bind literal in gateway source."
else
  GREP_RC=$?
  if [[ "$GREP_RC" -ne 1 ]]; then
    report_finding "Mesh boundary: could not scan gateway source."
  fi
fi

if [[ "$FINDINGS" -gt 0 ]]; then
  echo "Privacy static check FAILED with $FINDINGS finding(s)." >&2
  exit 1
fi

echo "Privacy static check PASSED (zero forbidden permissions, tracking SDKs, or plaintext secrets)."
exit 0
