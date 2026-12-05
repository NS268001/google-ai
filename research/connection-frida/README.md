# Connection and Frida compatibility investigation

Tracking: [#114](https://github.com/hoangsvit/google-ai/issues/114) (macOS certificate verification), [#120](https://github.com/hoangsvit/google-ai/issues/120) (Frida compatibility request). Related: [#131](https://github.com/hoangsvit/google-ai/pull/131) (macOS Play Store UI capture race; separate open PR).

## Baseline and scope

Release 1.3.0 / current main still pins Frida 16.5.9 in requirements.txt and ultra0.py. The proposed certifi-backed SSL context in #114 is not present in those inspected files. Do not assume the entire Frida 16.x series is compatible. This branch is a research-only workstream for connectivity and setup reliability, not a billing change.

## Investigation

- Reproduce TLS certificate validation with python.org Python and a controlled HTTPS endpoint on macOS; compare system/default trust and certifi where appropriate. Never disable hostname or certificate verification. Distinguish CA errors from connectivity failures.
- Inventory launcher dependency pins, host/server compatibility checks, and Android version constraints before evaluating any change. Compare exact supported host/server versions in isolated, authorized test environments. Keep the production pin until compatibility and rollback are established.
- Exercise ADB offline/unauthorized/no-device and multiple-device cases with mocked diagnostics. Keep explicit device authorization and existing security safeguards. Do not alter emulator fingerprints, payment checks or offer eligibility.
- Coordinate read-only UI capture work with PR #131 rather than duplicating it. Use mocks and non-payment diagnostics only; do not run live Google Play checkout in CI.

## Acceptance criteria

- Document OS, Python version, Android version, dependency version, and sanitized diagnostic status; never collect credentials, tokens, device identifiers or payment data.
- Provide actionable TLS errors and preserve verification; demonstrate with offline tests.
- Any proposed dependency support change must preserve default behavior until validated and avoid unsupported Android/Frida combinations.
- Run focused offline regression tests and report unverified hardware cases explicitly. Open a separate draft PR to dev only after a tested patch exists.

No fix has been validated or merged by creating this branch.
