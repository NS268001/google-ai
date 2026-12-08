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
