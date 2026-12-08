# Existing Pro → Ultra (research)

Open **Ultra → Upgrade existing Pro**. Existing one-shot and legacy controls remain unchanged.

## Play Billing prorated upgrade (`CHARGE_FULL_PRICE`)

Clicking **Upgrade existing Pro** starts the Play Billing upgrade scan directly (requires rooted Android, ADB, Frida 16.5.9, Google Play Store and Google One on the selected account/device):

1. **Read-only scan (`--scan`)**: Verifies the active Google Play account and queries active subscriptions through `BillingClient.queryPurchasesAsync` (`isAutoRenewing()` must be `True`) along with live monthly (`P1M`) quotes for **Ultra 20 TB** (`g1.20tb.v2`) and **Ultra 30 TB** (`g1.ai.pro`). No checkout is opened during scanning, and **Stop scan** can cancel the scan. If Play Store is older than 45.x, an informational notice warns about `DF-DFERH-01`.
2. **Review & approval**: Choose the active auto-renewing Pro subscription and target Ultra tier (`20 TB` or `30 TB`), inspect the monthly price due today, and review the `CHARGE_FULL_PRICE` billing warning. No guaranteed proration or conversion days are computed or promised.
3. **Open checkout (`--approve`)**: Re-verifies that the selected Pro subscription is still active and auto-renewing and the Ultra price has not changed, then launches one Google Play Billing flow (`SubscriptionUpdateParams` with `oldToken` and `replacementMode = 5`, `CHARGE_FULL_PRICE`).
4. **Manual confirmation on Android**: The toolkit never taps **Subscribe**. Check today's charge and confirm that the **Next charge date** in Google Play extends beyond 1 month as expected; if it only adds 1 month or fails, press Back without subscribing.

The research archives also contain automated `input tap` loops, direct `library.db` sqlite polling, and conflicting conversion formulas (`~39%` vs linear monthly rate). Those unverified estimates, automated Subscribe taps, fallback paid transactions, and direct `library.db` token loops are not included.

## Validation

- Unit tests cover valid/invalid date helpers, ambiguous/offline device handling, Play Store version parsing, Play Billing `queryPurchasesAsync` validation, `CHARGE_FULL_PRICE` (`mode=5`) launch arguments, changed-offer/auto-renew-off fail-closed guards, and token redaction.
- Offline TUI regression covers triggering the Play Billing scan directly from **Upgrade existing Pro**, cancelling or confirming in `ProToUltraReview` (`20 TB` / `30 TB`), `autoRenewing=False` notices, and preserving the existing bundle flow.
- Live device scan, live `CHARGE_FULL_PRICE` checkout, actual proration credit, pricing, and upgrade activation have not been verified on hardware by this research branch.
