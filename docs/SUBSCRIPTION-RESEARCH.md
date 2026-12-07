# Subscription diagnostics research

Experimental standalone classifier; not part of the dashboard or any checkout flow.

Run from the repository root with Python 3.10+:

```sh
python subscription_diagnostics.py
python -m unittest discover -s tests -p 'test_subscription_diagnostics.py' -v
```

1. Open [Google One](https://one.google.com/settings) and confirm the intended account and its **current** membership (not an advertised upgrade).
2. Open [Google Play Subscriptions](https://play.google.com/store/account/subscriptions) for the same account and verify the owned Google One subscription and state, if present. Use NONE only when the relevant list was fully checked.
3. Enter the exact English plan label and state at the prompts. Unknown or unsupported labels remain UNKNOWN. Do not enter account identifiers, receipts, tokens or payment details.

The output distinguishes matching owned subscriptions, different plans, and no owned Play subscription. Absence of a Play subscription does not establish the source of membership (family, partner, direct web billing, or otherwise). Expired or pending transactions are not active ownership. No eligibility or proration is inferred.

The current implementation classifies manually verified observations, not live Android or Google API results. Google Play Billing is app-scoped; no private database reader, injection, account switching, checkout, or payment is used. No inputs are persisted. Exact English labels are an experimental limitation. Future device UI research requires redacted fixtures, explicit page/account confirmation, and separate review.

Live account/device validation remains outstanding. Do not interpret the diagnostic as proof of upgrade eligibility or guaranteed pricing.

## Android foreground probe (experimental)

Open the relevant screen manually on the authorized device and intended account. Run one command per screen:

```sh
python subscription_ui_probe.py --page membership
python subscription_ui_probe.py --page subscription
```

For multiple ADB transports, supply the intended device explicitly with `--serial`. The probe reads the current accessibility hierarchy only, checks the expected application and page heading, and reports one recognized plan candidate or UNKNOWN. It does not navigate, tap, switch accounts, require root, inject code, or invoke billing. A temporary UI dump is created on the device and cleanup is attempted even on failure; do not share a raw dump. No raw UI or device identifiers are printed by the probe.

Candidate output does not establish account identity, ownership, billing state, or eligibility. Confirm these independently; do not treat the candidate as authorization for any checkout. Page headings and exact English plan labels are based on synthetic fixtures, not verified live UI captures. Unrecognized locales and ambiguous screens return UNKNOWN.

Offline test command:

```sh
python -m unittest discover -s tests -p 'test_subscription*.py' -v
```

This branch is based on main; no stable launcher, dashboard or payment flow is modified.
