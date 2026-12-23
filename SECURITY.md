# Security Policy

## Scope & Security Boundaries

Hermes Horizon is designed around strict privacy and local-first boundaries:

- Loopback-only HTTPS gateway by default (`127.0.0.1:8643`)
- Opt-in, owner-only, default-OFF private mesh access
- Biometric and device-credential lock gate with automatic re-lock on pause
- `FLAG_SECURE` window protection and `android:allowBackup="false"`
- Encrypted offline FIFO queue (`Room + SQLCipher`)
- Zero telemetry and statically allowlisted dependencies/permissions

## Reporting a Vulnerability

Because this project is in pre-release development, **please do not open a public GitHub issue for security vulnerabilities.**

Instead, report potential issues privately using **GitHub Security Advisories** (the repository's **Security → Report a vulnerability** tab). Include:

- A brief description of the issue and affected component (`android/`, `gateway/`, `scripts/`)
- Steps to reproduce or a minimal proof of concept
- Potential impact and any suggested remediation

We will acknowledge reports and coordinate a fix before public disclosure.
