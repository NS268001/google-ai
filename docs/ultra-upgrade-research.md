# Existing Pro → Ultra (research)

Open **Ultra → Upgrade existing Pro**. Existing one-shot and legacy controls remain unchanged. This independent review does not require root or Frida.

1. Select the intended Android device/account using the existing dashboard. Click **Open Google One on Android** to open the official app through its launcher activity. Confirm the intended account and active Pro plan in Google One. If the launch fails, open the app manually. The Play subscriptions link is also available.
2. Enter the Pro expiry or renewal date shown by Google, in YYYY-MM-DD format. The review calculates the remaining calendar days locally; it does not independently read subscription details or determine eligibility.
3. Select Ultra 20 TB or 30 TB for review. In Google One, check whether the target tier is offered and open its official change-plan screen. Enter the amount due today (including currency) and quoted next charge date if shown. These are user-entered values, not authenticated billing records.
4. Click **Review entered details** to compare remaining Pro days with the quoted next charge date. No guaranteed conversion days or price are calculated. Confirm only in Google's own checkout and verify activation there. If Google reports ineligibility, stop.

The two research archives describe different conversion estimates and the universal version automates payments and races subscription state changes. Their claims are unverified; binaries, private purchase-token readers, automated payment steps and timing logic are not included. No automatic checkout, fallback paid transaction, refund claim or activation verification is implemented.

## Validation

- Unit tests cover valid/invalid date calculations, ambiguous/offline device handling, and the explicit Android app launch arguments.
- Offline TUI regression covers opening/closing the screen, review inputs and preserving the existing bundle action.
- Live app launch, eligibility, actual credit, pricing and upgrade activation have not been verified by this research branch.
- Automatic subscription inspection requires an authorized supported data source. This screen instead uses data users verify in Google's own UI.
