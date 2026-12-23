# Contributing to Hermes Horizon

Thank you for your interest in contributing! Hermes Horizon is an independent, pre-release, hardened Android companion and HTTPS gateway for Hermes Agent (not affiliated with Hermes, Hermes Mobile, or Nous Research).

## Before You Start

- Browse existing GitHub Issues or open a new issue to discuss larger features or architectural changes before sending a pull request.
- Never commit secrets, tokens, private keys, local machine paths (`/Users/...`, `/Volumes/...`), personal identifiers, or `android/local.properties`.

## Local Setup

```bash
git clone https://github.com/babureddy-h/hermes-horizon.git
cd hermes-horizon
bash scripts/install-hooks.sh
```

See the [Getting Started section of README.md](README.md#getting-started-clone--build-pre-release) for Android SDK 35 / JDK 17 build commands and gateway setup.

## Repository Guardrails

All pull requests must preserve these core constraints:

1. **Design tokens only:** Keep UI colors and spacing inside `:core:design` (`DuskTokens`, `Spacing`) — no hardcoded hex colors in Compose UI files.
2. **Zero telemetry & minimal permissions:** Do not introduce analytics, crash-reporting, or ad SDKs, and do not expand Android permissions beyond the allowlist (`INTERNET`, `ACCESS_NETWORK_STATE`, `USE_BIOMETRIC`, `POST_NOTIFICATIONS`).
3. **Hardened defaults:** Preserve `FLAG_SECURE`, pause re-lock, `android:allowBackup="false"`, `Room + SQLCipher` encryption for offline queues, and default-OFF private mesh access.
4. **Immutable contract suite:** `tests/` is protected by a pre-commit hook and CI check. Do not weaken or alter existing contract assertions to make a change pass.

## Checks to Run Before Opening a PR

```bash
bash scripts/static-checks.sh
bash scripts/check-theme-tokens.sh --check
```

If you touch Android code, verify the build compiles cleanly:

```bash
cd android
./gradlew :core:design:dumpTokens :app:assembleDebug :app:assembleInternal
```

## Pull Request Style

- Keep PRs focused, small, and easy to review.
- Describe what changed, why, and how you tested it.
- By contributing, you agree that your contributions will be licensed under the repository's [MIT License](LICENSE).
