<p align="center">
  <img src="docs/assets/banner.png" alt="Hermes Horizon — Private, local-first Android companion and HTTPS gateway for Hermes Agent" width="100%" />
</p>

> [!WARNING]
> **🚧 Work in Progress — Pre-Release Only (No Official Release Yet)**
>
> **Hermes Horizon is under active development and has not published an official release yet.**
> To try the current pre-release version, **clone this repository via Git** and build it locally (see [Getting Started](#getting-started-clone--build-pre-release)).
>
> **Contributors welcome!** If you're interested in local-first Android apps, Compose Material 3, A2UI streaming interfaces, or hardened FastAPI gateways, jump into the issues or open a pull request to help build it.

<p align="center">
  <img src="https://img.shields.io/badge/status-under%20active%20development-f2c14e?style=flat-square&labelColor=0e121a" alt="Status: Under Active Development" />
  <img src="https://img.shields.io/badge/release-pre--release%20(git%20only)-ffae83?style=flat-square&labelColor=0e121a" alt="Release: Pre-release (git only)" />
  <img src="https://img.shields.io/badge/Android-minSdk%2028%20%7C%20compileSdk%2035-7be0b0?style=flat-square&labelColor=0e121a" alt="Android minSdk 28 | compileSdk 35" />
  <img src="https://img.shields.io/badge/privacy-zero%20telemetry-7be0b0?style=flat-square&labelColor=0e121a" alt="Privacy: Zero Telemetry" />
  <img src="https://img.shields.io/badge/contributors-welcome-ffc7a8?style=flat-square&labelColor=0e121a" alt="Contributors Welcome" />
</p>

---

## What Is Hermes Horizon?

**Hermes Horizon** is a **private, local-first Android companion** and **localhost HTTPS gateway** for **Hermes Agent**. Instead of routing your conversations, approvals, or credentials through third-party cloud relays, your phone talks directly to your own machine over loopback/private transport with strict privacy guardrails built in from day one.

- **Local-first by default:** Loopback HTTPS FastAPI gateway (`127.0.0.1:8643`) with optional, owner-only, default-OFF private mesh access.
- **Hardened mobile client:** Biometric + device-credential lock gate, `FLAG_SECURE`, pause re-lock, `allowBackup="false"`, and Room + SQLCipher encrypted offline outbox queue.
- **Rich A2UI chat (in progress — Batch B003):** Atomic staged surfaces, validated forms, single/multi-select prompts, durable approval cards, masked ephemeral secret entry, and graceful plain-text fallbacks.
- **Zero telemetry:** No analytics, crash reporting, or ad SDKs — dependencies and permissions are statically allowlisted in CI.

---

## UI Preview — Batch B003 (F02) Mockups

These preview screenshots come directly from the latest **Batch B003 / F02** UI mockups designed by **Shuri** (`step-2.2-b003-ui-mockups.html`). They illustrate the target **Rich Streaming A2UI Chat & Interactive Prompts** experience currently under active development.

### Screens 1–4 · Streaming, Forms, Select & Suggested Answers

<p align="center">
  <img src="docs/assets/b003-mockups-1-4.png" alt="Hermes Horizon B003 UI Mockups — Screens 1 to 4: Streaming text and staged surfaces, validated forms, single and multi-select with trailing Other, and suggested answers with always-available typing" width="100%" />
</p>

### Screens 5–8 · Approvals, Secrets, Fallback & Offline Queue

<p align="center">
  <img src="docs/assets/b003-mockups-5-8.png" alt="Hermes Horizon B003 UI Mockups — Screens 5 to 8: Durable pending approval cards, masked live-only secret prompts, plain-text fallback for unsupported content, and encrypted offline FIFO retry queue" width="100%" />
</p>

| # | Screen | Scope | Key Behaviour |
| --- | --- | --- | --- |
| 1 | Streaming text, surface staged | `R-009` · `S11` | Text deltas stream live while surfaces stay hidden until atomically committed |
| 2 | Form — validation, then settled | `R-010` · `S12` | Field-level validation blocks invalid submits; valid forms lock read-only after one send |
| 3 | Single & multi-select, trailing Other | `R-011` · `R-013` · `S13` | Clean choice cards with optional custom `Other` input trailing every list |
| 4 | Suggested answers + free typing | `R-012` · `R-013` · `S14` | Quick-reply chips accelerate replies while the composer stays available |
| 5 | Approval — pending never vanishes | `R-014` · `S15` | Pending approvals persist across restarts until explicitly approved or denied |
| 6 | Secret prompt — masked, vanishes | `R-015` · `S16` | Masked live-only input; cleared on submit/cancel/dismiss, never stored or logged |
| 7 | Unsupported content fallback | `R-016` · `S17` | Unknown components degrade cleanly to plain text with a clear note — never a crash |
| 8 | Connection loss — explicit retry | `R-017` · `S18` | Coherent partial text, encrypted FIFO outbox surviving restart, explicit retry |

---

## Development Status & Roadmap

| Batch / Phase | Scope | Status |
| --- | --- | --- |
| **B001 · Epic 0** | Multi-module Android shell, Dusk design tokens (`DC-1`), lock gate, localhost HTTPS gateway, static privacy guards | ✅ Foundation complete (`0.1.0` internal) |
| **B002 · F01** | Core networking/session/storage (`Room + SQLCipher`), onboarding, settings, encrypted offline outbox queue, opt-in private mesh access (`R-001`–`R-008`), biometric/credential convergence fixes | ✅ Complete (`0.1.0` internal build candidate) |
| **B003 · F02** | Rich streaming A2UI chat & interactive prompts (`R-009`–`R-017`, `S11`–`S18` — mockups above) | 🚧 **In progress** (design & planning) |
| **Future Phases** | Desktop parity, companion/device tools, interconnected Vault dashboards, Phase 2 iOS | 🔮 Planned |

> **No binary/Play Store release is published yet.** Internal APK builds are currently local pre-release artifacts only.

---

## Brand Identity

| Wordmark / Logo | App Icon |
| :---: | :---: |
| <img src="docs/assets/logo.png" alt="Hermes Horizon Logo" width="420" /> | <img src="docs/assets/icon.png" alt="Hermes Horizon App Icon" width="112" /> |

Hermes Horizon uses the **Dusk** design system (`:core:design` — `DuskTokens`), built around calm low-glare dark surfaces and warm sunrise peach accents:

| Role | Token | Hex |
| --- | --- | --- |
| Background | `bg` | `#0a0d13` |
| Surfaces | `surface_s0` – `surface_s4` | `#0e121a` · `#141a25` · `#1a2130` · `#212a3b` · `#2b3548` |
| Primary Accent | `primary` / `primary_dim` | `#ffae83` / `#ffc7a8` |
| Success / Warning / Danger | `success` / `warning` / `danger` | `#7be0b0` / `#f2c14e` / `#ff8fa3` |
| Typography | `font_body` / `font_mono` | `RobotoFlex` / `RobotoMono` |

Editable vector sources live alongside the PNGs in `docs/assets/` (`banner.svg`, `logo.svg`, `icon.svg`).

---

## Repository Layout

- `android/` — Multi-module Gradle Android application (JDK 17, `compileSdk = 35`, `minSdk = 28`)
  - `:app` — Application shell (`HorizonApp`, `MainActivity` with `FLAG_SECURE` & pause re-lock, debug/internal `SeamReceiver`)
  - `:core:model` — Pure JVM domain model layer
  - `:core:design` — Pure JVM Dusk token layer (`DuskTokens`, `Spacing`, `dumpTokens` JSON exporter)
  - `:core:ui` — Compose Material 3 `ThemeRegistry`, `HorizonTheme`, and token-pure UI components
  - `:core:network` — Gateway HTTPS client and transport policy layer
  - `:core:session` — Session and connection state management
  - `:core:storage` — Persistent encrypted storage (Room + SQLCipher outbox queue)
  - `:feature:lock` — Biometric + device-credential authentication gate (`AuthController`, `BiometricAuth`, `LockGate`)
  - `:feature:onboarding` — Local-first pairing and setup flow
  - `:feature:settings` — App settings including owner-only, default-OFF private mesh access
- `gateway/` — Localhost-only HTTPS FastAPI gateway (`127.0.0.1:8643`, `/healthz`, `a2ui_v1_preview`)
- `scripts/` — Static privacy, theme-token, and immutability guards; dev TLS cert generator; QA runner
- `ci/` — Independent build/QA tool binding (`ci/tool-binding.txt`) and CI workflow (`ci/workflows/ci.yml`)
- `tests/` — Contract verification suite (`tests/contract/`, `tests/approved/`)
- `docs/assets/` — Branding assets (`banner`, `logo`, `icon` in SVG + PNG) and Shuri's B003 UI mockup screenshots

---

## Getting Started (Clone & Build Pre-Release)

Because there is no published release yet, build from source directly from Git:

```bash
git clone https://github.com/babureddy-h/hermes-horizon.git
cd hermes-horizon
```

### Build Variants

| Variant | `debuggable` | `allowBackup` | `BuildConfig.SEAM_ENABLED` | Purpose |
| --- | --- | --- | --- | --- |
| `debug` | `true` | `false` | `true` | Local development & debugging |
| `internal` | `false` | `false` | `true` | Release-like QA verification APK |
| `release` | `false` | `false` | `false` | Hardened release build (test seam disabled) |

### 1. Android Build & Token Export

Ensure `JAVA_HOME` (JDK 17) and `ANDROID_HOME` (Android SDK 35) are exported (**do not** create `android/local.properties`):

```bash
cd android
./gradlew :core:design:dumpTokens :app:assembleDebug :app:assembleInternal
```

### 2. Static Checks & Guards

```bash
bash scripts/install-hooks.sh
bash scripts/static-checks.sh
bash scripts/check-theme-tokens.sh --check
```

### 3. Local Gateway & QA Suite

```bash
python3 -m venv .venv
.venv/bin/pip install -r gateway/requirements.txt -r tests/requirements-dev.txt
bash scripts/gen-dev-cert.sh
PYTHONPATH=gateway .venv/bin/python -m horizon_gateway.main

# List or plan approved contract cases:
bash scripts/run_qa_suite.sh --list-cases
bash scripts/run_qa_suite.sh --plan --report build/qa-plan.md
```

---

## Privacy & Security Boundaries

- **Zero third-party tracking:** No analytics, crash reporting, or ad SDKs; dependencies are strictly allowlisted and checked by `scripts/check-privacy-static.sh`.
- **Minimal permissions:** Strictly `INTERNET`, `ACCESS_NETWORK_STATE`, `USE_BIOMETRIC`, and `POST_NOTIFICATIONS`, with `android:allowBackup="false"`.
- **Surface & lifecycle protection:** `FLAG_SECURE` is enforced on `MainActivity`, and auth state locks immediately on background/pause.
- **Encrypted offline storage:** Queued messages in the persistent FIFO outbox are encrypted at rest with Room + SQLCipher.
- **Opt-in private mesh access:** Remote-but-private mesh binding is strictly **OFF by default** and gated by explicit owner consent.
- **No secrets in repo:** Localhost-only gateway traffic (`127.0.0.1`); credentials belong strictly in environment variables or OS Keychain, never committed files.

---

## Join In & Contribute

Hermes Horizon is early and actively taking shape — **contributions, design feedback, bug reports, and security reviews are all welcome.**

1. **Pick a topic:** Check open GitHub Issues (especially **Batch B003 / F02** streaming A2UI chat stories) or open a new issue before starting large changes.
2. **Follow the guardrails:**
   - Keep UI styling inside `:core:design` tokens (`DuskTokens`) — no hardcoded hex colors in Compose screens.
   - Do not introduce analytics/tracking SDKs, extra permissions, or plaintext secrets.
   - Run `bash scripts/static-checks.sh` and `bash scripts/check-theme-tokens.sh --check` before opening a PR.
3. **Keep tests & contracts clean:** Pair behavioural changes with clear contract/unit coverage without weakening existing security checks.
