<p align="center">
  <img src="docs/assets/banner.png" alt="Hermes Horizon — Private, hardened mobile companion for local and cloud-hosted Hermes Agent instances" width="100%" />
</p>

> [!WARNING]
> **🚧 Work in Progress — Pre-Release Only (No Official Release Yet)**
>
> **Hermes Horizon is under active development and has not published an official release yet.**
> To try the current pre-release version, **clone this repository via Git** and build it locally (see [Getting Started](#getting-started-clone--build-pre-release)).
>
> **Contributors welcome!** If you're interested in hardened Android apps, Compose Material 3, rich streaming A2UI chat interfaces, or secure FastAPI gateways, jump into the issues or open a pull request to help build it.

> [!IMPORTANT]
> **Disclaimer & Trademark Notice**
>
> **Hermes Horizon is an independent project and is not part of, affiliated with, endorsed by, or sponsored by Hermes, Hermes Mobile, or Nous Research.**
> All trademarks, service marks, product names, logos, and copyrighted terms referenced in this repository belong strictly to their respective copyright owners. No ownership of any third-party brand or intellectual property is claimed here.

<p align="center">
  <img src="https://img.shields.io/badge/status-under%20active%20development-f2c14e?style=flat-square&labelColor=0e121a" alt="Status: Under Active Development" />
  <img src="https://img.shields.io/badge/release-pre--release%20(git%20only)-ffae83?style=flat-square&labelColor=0e121a" alt="Release: Pre-release (git only)" />
  <img src="https://img.shields.io/badge/Android-minSdk%2028%20%7C%20compileSdk%2035-7be0b0?style=flat-square&labelColor=0e121a" alt="Android minSdk 28 | compileSdk 35" />
  <img src="https://img.shields.io/badge/privacy-zero%20telemetry-7be0b0?style=flat-square&labelColor=0e121a" alt="Privacy: Zero Telemetry" />
  <img src="https://img.shields.io/badge/contributors-welcome-ffc7a8?style=flat-square&labelColor=0e121a" alt="Contributors Welcome" />
</p>

---

## What Is Hermes Horizon?

**Hermes Horizon** is a mobile companion app for **Hermes Agent** — similar in purpose to **Nous Research's recently released Hermes Mobile**, letting you install the app on your phone and connect directly to your **local or cloud-hosted Hermes instances** from anywhere.

Where Hermes Horizon goes further is its focus on **hardened mobile security**, **rich interactive A2UI chat**, and **zero telemetry** — adding capabilities not found in the standard mobile experience.

### How It Works

1. **Install on your phone** — build the Android companion locally from this repository.
2. **Connect to your Hermes instance** — talk directly to your own **local** machine (default loopback HTTPS gateway at `127.0.0.1:8643`), an **opt-in private mesh** address, or a **cloud-hosted** Hermes instance.
3. **Chat, review, and approve safely** — stream answers, complete inline forms, pick choices, approve sensitive actions, and pass one-time secrets without exposing them to chat history or logs.
4. **Stay protected offline** — if your connection drops, partial responses are preserved and new messages queue in encrypted storage until you reconnect.

### What Makes It Different From Hermes Mobile

- **Hardened mobile client:** Biometric and device-credential lock gate, screen-capture protection (`FLAG_SECURE`), automatic re-lock on background/pause, backups disabled (`allowBackup="false"`), and minimal allowlisted permissions.
- **Rich A2UI chat:** Live streaming replies paired with atomic staged cards, validated inline forms, single/multi-select pickers with a custom **Other** field, and quick-reply chips where free typing is always available.
- **Safer approvals & one-time secrets:** Pending approvals survive app restarts until you explicitly approve or deny; one-time secret prompts are masked, live-only, and never saved to history, logs, or disk.
- **Encrypted offline queue & graceful fallbacks:** Offline messages stay encrypted on device (`Room + SQLCipher`) and deliver in order with no duplicates, while unsupported content degrades cleanly to readable plain text.
- **Zero telemetry:** No analytics, crash reporting, or ad SDKs — enforced automatically by static CI checks.
- **More planned:** Desktop parity, companion device tools, connected dashboards, and an iOS companion.

---

## UI Preview

Each screen below shows one part of the rich streaming chat and interactive prompt experience being built for Hermes Horizon.

<table>
  <tr>
    <td width="250" align="center" valign="middle">
      <img src="docs/assets/screens/screen-1-streaming.png" alt="Live streaming text and staged cards" width="220" />
    </td>
    <td valign="middle">
      <h3>Live Streaming &amp; Staged Cards</h3>
      <p>Replies stream in word by word while interactive cards stay hidden until complete, then appear all at once — never half-drawn.</p>
    </td>
  </tr>
  <tr>
    <td width="250" align="center" valign="middle">
      <img src="docs/assets/screens/screen-2-forms.png" alt="Inline forms with validation" width="220" />
    </td>
    <td valign="middle">
      <h3>Inline Forms with Validation</h3>
      <p>Checks required fields before you can send. After submitting once, the form locks read-only to prevent duplicate entries.</p>
    </td>
  </tr>
  <tr>
    <td width="250" align="center" valign="middle">
      <img src="docs/assets/screens/screen-3-select.png" alt="Single and multi-select choices" width="220" />
    </td>
    <td valign="middle">
      <h3>Single &amp; Multi-Select Choices</h3>
      <p>Pick one option or check several in a single card. Every list ends with an <strong>Other</strong> option for a custom answer.</p>
    </td>
  </tr>
  <tr>
    <td width="250" align="center" valign="middle">
      <img src="docs/assets/screens/screen-4-suggestions.png" alt="Suggested replies and free typing" width="220" />
    </td>
    <td valign="middle">
      <h3>Suggested Replies &amp; Free Typing</h3>
      <p>Tap a quick-reply chip for speed, or type freely at any time — the message box never disappears.</p>
    </td>
  </tr>
  <tr>
    <td width="250" align="center" valign="middle">
      <img src="docs/assets/screens/screen-5-approval.png" alt="Persistent approval requests" width="220" />
    </td>
    <td valign="middle">
      <h3>Persistent Approval Requests</h3>
      <p>Sensitive actions wait until you tap <strong>Approve</strong> or <strong>Deny</strong>. Pending requests stay visible even after an app restart.</p>
    </td>
  </tr>
  <tr>
    <td width="250" align="center" valign="middle">
      <img src="docs/assets/screens/screen-6-secret.png" alt="One-time masked secret prompt" width="220" />
    </td>
    <td valign="middle">
      <h3>One-Time Masked Secret Entry</h3>
      <p>Masks passcodes and tokens, clears them immediately after use or dismissal, and never writes them to history, logs, or disk.</p>
    </td>
  </tr>
  <tr>
    <td width="250" align="center" valign="middle">
      <img src="docs/assets/screens/screen-7-fallback.png" alt="Graceful plain-text fallback" width="220" />
    </td>
    <td valign="middle">
      <h3>Graceful Plain-Text Fallback</h3>
      <p>Displays unsupported content as readable plain text with a brief note instead of crashing or showing a blank card.</p>
    </td>
  </tr>
  <tr>
    <td width="250" align="center" valign="middle">
      <img src="docs/assets/screens/screen-8-offline.png" alt="Offline mode and encrypted retry queue" width="220" />
    </td>
    <td valign="middle">
      <h3>Offline Mode &amp; Retry Queue</h3>
      <p>Keeps partial answers when the connection drops and queues new messages encrypted on device to deliver in order once back online.</p>
    </td>
  </tr>
</table>

---

## Development Status

> **No binary or Play Store release is published yet.** Builds are currently local pre-release artifacts compiled from source.

### What's Done

- Multi-module Android app shell with the calm dark **Dusk** design system
- Biometric and device-credential lock gate with screen capture protection (`FLAG_SECURE`) and automatic pause re-lock
- Localhost-only HTTPS FastAPI gateway with health checks and static security guards
- Core networking, session handling, onboarding, and settings
- Encrypted offline message queue (`Room + SQLCipher`) and opt-in, default-OFF private mesh access
- Automated static checks for privacy allowlists, minimal permissions, and design-token hygiene

### Coming Next

- Rich live-streaming A2UI chat with staged cards, validated inline forms, choice pickers, and quick-reply chips
- Persistent approval requests and one-time masked secret prompts
- Graceful plain-text fallbacks and explicit offline retry UX
- Desktop parity, companion device tools, and connected dashboards
- iOS companion app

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

Editable vector sources live alongside the PNGs in `docs/assets/` (`banner.svg`, `logo.svg`).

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
- `docs/assets/` — Branding assets (`banner` and `logo` in SVG + PNG, app `icon.png`) and UI preview screenshots (`screens/`)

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

1. **Pick a topic:** Browse open GitHub Issues or open a new issue before starting larger changes.
2. **Follow the guardrails:**
   - Keep UI styling inside `:core:design` tokens (`DuskTokens`) — no hardcoded hex colors in Compose screens.
   - Do not introduce analytics/tracking SDKs, extra permissions, or plaintext secrets.
   - Run `bash scripts/static-checks.sh` and `bash scripts/check-theme-tokens.sh --check` before opening a PR.
3. **Keep tests & contracts clean:** Pair behavioural changes with clear contract/unit coverage without weakening existing security checks.

See [CONTRIBUTING.md](CONTRIBUTING.md) for full contributor guidelines, [SECURITY.md](SECURITY.md) for private vulnerability reporting, and [LICENSE](LICENSE) (MIT) for licensing terms.
