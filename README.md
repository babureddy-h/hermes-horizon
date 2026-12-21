# Hermes Horizon

Private, local-first Android companion and macOS localhost gateway foundation (Sprint 1 — Epic 0).

## Repository Layout

- `android/` — Multi-module Gradle Android application (JDK 17, `compileSdk = 35`, `minSdk = 28`)
  - `:app` — Application shell (`HorizonApp`, `MainActivity` with `FLAG_SECURE` & pause re-lock, debug/internal `SeamReceiver`)
  - `:core:model` — Pure JVM model module scaffold for upcoming epics
  - `:core:design` — Pure JVM Dusk token layer (`DuskTokens`, `Spacing`, `dumpTokens` JSON exporter)
  - `:core:ui` — Compose Material 3 `ThemeRegistry`, `HorizonTheme`, and token-pure UI components
  - `:feature:lock` — Biometric + device-credential authentication gate (`AuthController`, `BiometricAuth`, `LockGate`)
- `gateway/` — Localhost-only HTTPS FastAPI stub (`127.0.0.1:8643`, `/healthz`)
- `scripts/` — Static privacy/token/immutability guards, dev TLS cert generator, and QA runner
- `ci/` — Independent build/QA tool binding (`ci/tool-binding.txt`) and CI workflow (`ci/workflows/ci.yml`)
- `tests/` — Immutable contract verification suite (`tests/contract/`, `tests/approved/sprint1-b001.txt`)

## Build Variants

| Variant | `debuggable` | `allowBackup` | `BuildConfig.SEAM_ENABLED` | Purpose |
| --- | --- | --- | --- | --- |
| `debug` | `true` | `false` | `true` | Local development & debugging |
| `internal` | `false` | `false` | `true` | Release-like QA verification APK |
| `release` | `false` | `false` | `false` | Hardened release build (test seam disabled) |

## Build & Token Export

Ensure `JAVA_HOME` (JDK 17) and `ANDROID_HOME` are exported (do not create `android/local.properties`):

```bash
cd android
./gradlew :core:design:dumpTokens :app:assembleDebug :app:assembleInternal
```

## Static Checks & Guards

```bash
bash scripts/install-hooks.sh
bash scripts/static-checks.sh
bash scripts/check-theme-tokens.sh --self-test
```

## Local Gateway & Independent QA Suite

```bash
.venv/bin/pip install -r gateway/requirements.txt -r tests/requirements-dev.txt
bash scripts/gen-dev-cert.sh
PYTHONPATH=gateway .venv/bin/python -m horizon_gateway.main

# List or plan approved contract cases (executed independently by qa_tool=opencode-worker):
bash scripts/run_qa_suite.sh --list-cases
bash scripts/run_qa_suite.sh --plan --report build/qa-plan.md
```

## Privacy & Security Boundaries

- **Zero third-party tracking**: No analytics, crash reporting, or ad SDKs; dependencies are strictly allowlisted.
- **Minimal permissions**: Only `INTERNET`, `ACCESS_NETWORK_STATE`, `USE_BIOMETRIC`, and `POST_NOTIFICATIONS`, with `android:allowBackup="false"`.
- **Surface & lifecycle protection**: `FLAG_SECURE` is enforced on `MainActivity` and auth state locks immediately on background/pause.
- **No secrets on disk**: Localhost-only gateway traffic (`127.0.0.1`); credentials live strictly in environment variables or macOS Keychain, never in repository files.
