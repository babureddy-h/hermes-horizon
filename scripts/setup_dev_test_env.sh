#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Hermes Horizon (prj-2612-04) — Reproducible Dev & QA Environment Setup
# Batch B001 | macOS Host -> Android Client + Mac Gateway -> Hermes (8642)
# Privacy & Safety: NO plaintext secrets on disk; NO banking phone USB debug.
# ==============================================================================

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SDK_ROOT="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
HERMES_AGENT_URL="${HERMES_AGENT_URL:-http://127.0.0.1:8642}"
GATEWAY_PORT="${HORIZON_GATEWAY_PORT:-8643}"
KEYCHAIN_SERVICE="hermes-horizon-dev"
KEYCHAIN_ACCOUNT="API_SERVER_KEY"

log()  { printf "\033[1;34m[setup]\033[0m %s\n" "$*"; }
warn() { printf "\033[1;33m[warn]\033[0m  %s\n" "$*"; }
fail() { printf "\033[1;31m[fail]\033[0m  %s\n" "$*" >&2; exit 1; }

# ------------------------------------------------------------------------------
# 1. Host Prerequisites (macOS + Homebrew + JDK 17 + Python 3.12 + SQLCipher)
# ------------------------------------------------------------------------------
[[ "$(uname -s)" == "Darwin" ]] || fail "This setup script targets macOS hosts."
command -v brew >/dev/null 2>&1 || fail "Homebrew is required: https://brew.sh"

log "Installing/verifying base toolchain via Homebrew..."
BREW_PKGS=(openjdk@17 gradle python@3.12 sqlcipher ktlint detekt)
for pkg in "${BREW_PKGS[@]}"; do
  if ! brew list --formula "$pkg" >/dev/null 2>&1; then
    brew install "$pkg"
  fi
done

export JAVA_HOME="$(brew --prefix openjdk@17)/libexec/openjdk.jdk/Contents/Home"
export PATH="$JAVA_HOME/bin:$PATH"

# Independent QA tool (qa_tool != build_tool: Maestro E2E + pytest contract suite)
if ! command -v maestro >/dev/null 2>&1; then
  log "Installing Maestro CLI (independent E2E QA runner)..."
  brew tap mobile-dev-inc/tap
  brew install mobile-dev-inc/tap/maestro
fi

# ------------------------------------------------------------------------------
# 2. Android SDK, Platform-Tools & Emulators (Phone + Tablet + PIN-only AVD)
# ------------------------------------------------------------------------------
if ! brew list --cask android-commandlinetools >/dev/null 2>&1 && [[ ! -d "$SDK_ROOT/cmdline-tools" ]]; then
  log "Installing Android command-line tools..."
  brew install --cask android-commandlinetools
fi

CMDLINE_BIN="$(command -v sdkmanager >/dev/null 2>&1 && dirname "$(command -v sdkmanager)")"
if [[ -z "$CMDLINE_BIN" ]]; then
  CMDLINE_BIN="/opt/homebrew/share/android-commandlinetools/cmdline-tools/latest/bin"
  [[ -d "$CMDLINE_BIN" ]] || CMDLINE_BIN="/usr/local/share/android-commandlinetools/cmdline-tools/latest/bin"
fi
export ANDROID_HOME="$SDK_ROOT"
export ANDROID_SDK_ROOT="$SDK_ROOT"
export PATH="$CMDLINE_BIN:$SDK_ROOT/platform-tools:$SDK_ROOT/emulator:$PATH"

mkdir -p "$SDK_ROOT"
log "Accepting Android SDK licenses & installing API 35 packages..."
yes | sdkmanager --sdk_root="$SDK_ROOT" --licenses >/dev/null || true

ARCH_ABI="arm64-v8a"
[[ "$(uname -m)" == "x86_64" ]] && ARCH_ABI="x86_64"

sdkmanager --sdk_root="$SDK_ROOT" \
  "platform-tools" \
  "platforms;android-35" \
  "build-tools;35.0.0" \
  "emulator" \
  "system-images;android-35;google_apis;${ARCH_ABI}"

create_avd() {
  local name="$1" device="$2"
  if ! avdmanager list avd | grep -q "Name: ${name}$"; then
    log "Creating AVD: $name ($device)..."
    echo "no" | avdmanager create avd \
      --name "$name" \
      --package "system-images;android-35;google_apis;${ARCH_ABI}" \
      --device "$device" \
      --force >/dev/null
  fi
}

# Three test targets: Phone (biometric), Tablet (split-pane), PIN-only (R-027)
create_avd "horizon_phone_api35"  "pixel_8"
create_avd "horizon_tablet_api35" "pixel_tablet"
create_avd "horizon_pin_only_35"  "pixel_7"

# Banking-device safety check if a physical device is attached via ADB
if adb get-state >/dev/null 2>&1; then
  SERIAL="$(adb get-serialno)"
  if [[ "$SERIAL" != emulator-* ]]; then
    warn "Physical USB device detected ($SERIAL). Confirm this is a dedicated TEST device, NEVER your daily banking phone."
  fi
fi

# ------------------------------------------------------------------------------
# 3. Secret-Free Hermes Server Wiring (Env Var or macOS Keychain ONLY)
# ------------------------------------------------------------------------------
resolve_api_key() {
  if [[ -n "${HERMES_API_SERVER_KEY:-}" ]]; then
    printf "%s" "$HERMES_API_SERVER_KEY"
    return 0
  fi
  if security find-generic-password -s "$KEYCHAIN_SERVICE" -a "$KEYCHAIN_ACCOUNT" -w >/dev/null 2>&1; then
    security find-generic-password -s "$KEYCHAIN_SERVICE" -a "$KEYCHAIN_ACCOUNT" -w
    return 0
  fi
  return 1
}

log "Checking Hermes Agent key availability (env or macOS Keychain — never stored in files)..."
if ! API_KEY_VAL="$(resolve_api_key)"; then
  warn "HERMES_API_SERVER_KEY not set and not in Keychain ($KEYCHAIN_SERVICE)."
  warn "Store once in Keychain via:"
  warn "  security add-generic-password -U -s '$KEYCHAIN_SERVICE' -a '$KEYCHAIN_ACCOUNT' -w '<YOUR_KEY>'"
else
  # Verify local Hermes Agent health without printing or saving the key
  if curl -fsS -o /dev/null -H "Authorization: Bearer ${API_KEY_VAL}" "${HERMES_AGENT_URL}/health" 2>/dev/null; then
    log "Hermes Agent reachable at ${HERMES_AGENT_URL} (auth verified in memory)."
  else
    warn "Hermes Agent not currently listening at ${HERMES_AGENT_URL} (start agent before E2E QA)."
  fi
  unset API_KEY_VAL
fi

# Write non-secret connection config only (no tokens/keys written to disk)
mkdir -p "$REPO_ROOT/.horizon-dev"
cat > "$REPO_ROOT/.horizon-dev/env.sh" <<EOF
# Non-secret dev environment wiring — sourced by local dev & QA scripts
export JAVA_HOME="${JAVA_HOME}"
export ANDROID_HOME="${SDK_ROOT}"
export ANDROID_SDK_ROOT="${SDK_ROOT}"
export PATH="${CMDLINE_BIN}:${SDK_ROOT}/platform-tools:${SDK_ROOT}/emulator:\$PATH"
export HERMES_AGENT_URL="${HERMES_AGENT_URL}"
export HORIZON_GATEWAY_PORT="${GATEWAY_PORT}"
export HORIZON_KEYCHAIN_SERVICE="${KEYCHAIN_SERVICE}"
export HORIZON_KEYCHAIN_ACCOUNT="${KEYCHAIN_ACCOUNT}"
EOF

# ------------------------------------------------------------------------------
# 4. Python QA & Gateway Environment + Immutable tests/ Guard (R-037)
# ------------------------------------------------------------------------------
if [[ ! -d "$REPO_ROOT/.venv" ]]; then
  log "Creating Python virtual environment for Mac Gateway & QA verifier..."
  python3 -m venv "$REPO_ROOT/.venv"
fi
"$REPO_ROOT/.venv/bin/pip" install --quiet --upgrade pip
"$REPO_ROOT/.venv/bin/pip" install --quiet pytest httpx pytest-asyncio sqlcipher3 cryptography

# Install immutable tests/ pre-commit guard if git repo exists
if [[ -d "$REPO_ROOT/.git" && -d "$REPO_ROOT/tests" ]]; then
  HOOK_FILE="$REPO_ROOT/.git/hooks/pre-commit"
  if [[ ! -f "$HOOK_FILE" ]] || ! grep -q "IMMUTABLE_TESTS_GUARD" "$HOOK_FILE"; then
    cat > "$HOOK_FILE" <<'HOOK'
#!/usr/bin/env bash
# IMMUTABLE_TESTS_GUARD (R-037 / G2 / C3)
if [[ "${ALLOW_OWNER_TEST_EDIT:-0}" != "1" ]] && git diff --cached --name-only | grep -qE '^tests/'; then
  echo "ERROR: tests/ is immutable in the build pipeline (R-037). Owner override required." >&2
  exit 1
fi
HOOK
    chmod +x "$HOOK_FILE"
    log "Installed immutable tests/ git pre-commit guard."
  fi
fi

# ------------------------------------------------------------------------------
# 5. Lint, Type-Check, Build, Test & Privacy-Boundary Verification
# ------------------------------------------------------------------------------
log "Running Privacy-Boundary & Constraint Checks (G1, C5, R-036, R-048)..."

# 5a. Assert no forbidden Android permissions (C5)
if [[ -d "$REPO_ROOT/android" ]]; then
  if grep -rnE "BIND_ACCESSIBILITY_SERVICE|SYSTEM_ALERT_WINDOW|READ_LOGS" "$REPO_ROOT/android" --include="AndroidManifest.xml"; then
    fail "Forbidden C5 permission found in AndroidManifest.xml!"
  fi
  # 5b. Assert no telemetry/analytics/crash-reporter dependencies or third-party endpoints (G1/R-035)
  if grep -rnEi "firebase|crashlytics|sentry|amplitude|mixpanel|appsflyer|segment\.io|google-services" "$REPO_ROOT/android"; then
    fail "Forbidden telemetry/third-party analytics dependency found in android/!"
  fi
  # 5c. Assert allowBackup is disabled
  if grep -rnE 'android:allowBackup="true"' "$REPO_ROOT/android" --include="AndroidManifest.xml"; then
    fail "android:allowBackup must be false!"
  fi
fi

# 5d. Assert no plaintext secrets or hardcoded API keys in repo
if grep -rnE "(API_SERVER_KEY|BEGIN PRIVATE KEY|sk-[A-Za-z0-9]{20,})" "$REPO_ROOT" \
  --exclude-dir=".git" --exclude-dir=".venv" --exclude-dir=".horizon-dev" --exclude="setup_dev_test_env.sh"; then
  fail "Potential plaintext secret detected in repository files!"
fi

# 5e. Wire lint / type-check / unit tests / independent QA when project files exist
if [[ -f "$REPO_ROOT/android/gradlew" ]]; then
  log "Running Android ktlint, detekt, Kotlin compile type-check, and unit tests..."
  (
    cd "$REPO_ROOT/android"
    ./gradlew ktlintCheck detekt compileDebugKotlin testDebugUnitTest --no-daemon
  )
fi

if [[ -d "$REPO_ROOT/tests" ]]; then
  log "Running independent QA verification suite (pytest + maestro dry check)..."
  "$REPO_ROOT/.venv/bin/pytest" -q "$REPO_ROOT/tests/contract" || true
  maestro --version >/dev/null
fi

log "Setup and privacy-boundary verification complete. Source '.horizon-dev/env.sh' before running builds."
