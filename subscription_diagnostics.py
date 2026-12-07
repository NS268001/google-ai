"""Experimental, offline classification of user-verified subscription details.

Only pass the current-plan label from Google One and the current owned
subscription from Google Play, for the same manually verified account.
Offer listings, ads and checkout previews are not evidence of ownership.
No network, device access, credentials, or billing operations.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import re
import unicodedata


UNKNOWN = "UNKNOWN"
AI_PLANS = {"AI_PLUS", "AI_PRO", "AI_ULTRA"}
_PLAN_NAMES = {
    "google ai plus": "AI_PLUS",
    "google ai pro": "AI_PRO",
    "google ai ultra": "AI_ULTRA",
    "google one basic": "GOOGLE_ONE_STORAGE",
    "google one standard": "GOOGLE_ONE_STORAGE",
    "google one premium": "GOOGLE_ONE_STORAGE",
}
_STORAGE = re.compile(r"\s*\(\s*\d+(?:[.,]\d+)?\s*(?:gb|tb)\s*\)\s*$")


def classify_plan(label: str) -> str:
    """Accept an exact recognized plan label, optionally with storage suffix."""
    text = " ".join(unicodedata.normalize("NFKC", label).casefold().split())
    return _PLAN_NAMES.get(_STORAGE.sub("", text), UNKNOWN)


def detect_membership(label: str, *, current_plan_verified: bool = False,
                      no_membership_verified: bool = False) -> str:
    """Missing, ambiguous or unverified labels do not mean FREE."""
    if not current_plan_verified:
        return UNKNOWN
    if no_membership_verified:
        return "FREE" if not label.strip() else UNKNOWN
    return classify_plan(label)


def detect_subscription(label: str, *, state: str = UNKNOWN,
                        same_account_verified: bool = False) -> tuple[str, str]:
    """Classify a manually checked owned subscription, not an available offer.

    NONE requires explicit verification of the entire relevant Play list.
    CANCELLED_ACTIVE means cancelled but still valid through the expiry date.
    """
    if not same_account_verified:
        return UNKNOWN, UNKNOWN
    if state == "NONE":
        return (state, UNKNOWN) if not label.strip() else (UNKNOWN, UNKNOWN)
    if state not in {"ACTIVE", "CANCELLED_ACTIVE", "EXPIRED", "PENDING"}:
        return UNKNOWN, UNKNOWN
    return (state, classify_plan(label)) if label.strip() else (UNKNOWN, UNKNOWN)


@dataclass(frozen=True)
class Diagnosis:
    membership_plan: str
    play_subscription_status: str
    play_subscription_plan: str
    relationship: str
    upgrade_eligible: None = None
    proration_eligible: None = None


def diagnose(*, membership_label: str = "", subscription_label: str = "",
             membership_verified: bool = False, no_membership_verified: bool = False,
             same_account_verified: bool = False, play_state: str = UNKNOWN) -> Diagnosis:
    membership = detect_membership(membership_label,
                                    current_plan_verified=membership_verified,
                                    no_membership_verified=no_membership_verified)
    status, subscription = detect_subscription(subscription_label, state=play_state,
                                               same_account_verified=same_account_verified)
    relationship = UNKNOWN
    if membership in AI_PLANS:
        if status in {"ACTIVE", "CANCELLED_ACTIVE"} and subscription == membership:
            relationship = "MATCHING_OWNED_PLAY_SUBSCRIPTION"
        elif status in {"ACTIVE", "CANCELLED_ACTIVE"} and subscription != UNKNOWN:
            relationship = "DIFFERENT_PLAY_PLAN"
        elif status == "NONE":
            relationship = "NO_OWNED_PLAY_SUBSCRIPTION"
    return Diagnosis(membership, status, subscription, relationship)


def main() -> None:
    print("Research only: verify the same account on Google One and Google Play.")
    print("Do not enter emails, payment details, tokens, or account IDs.")
    try:
        if input("Confirmed current membership page and account? [y/N] ").strip().lower() != "y":
            print(json.dumps(asdict(diagnose()), indent=2))
            return
        label = input("Current plan name (exact English label; blank if unavailable): ")
        free = (not label.strip() and
                input("Explicitly verified no membership? [y/N] ").strip().lower() == "y")
        same = input("Checked Google Play Subscriptions for the same account? [y/N] ").strip().lower() == "y"
        state, subscription = UNKNOWN, ""
        if same:
            state = input("Owned Google One subscription status [ACTIVE/CANCELLED_ACTIVE/EXPIRED/PENDING/NONE/UNKNOWN]: ").strip().upper()
            if state in {"ACTIVE", "CANCELLED_ACTIVE", "EXPIRED", "PENDING"}:
                subscription = input("Owned subscription plan name (exact English label): ")
        result = diagnose(membership_label=label, subscription_label=subscription,
                          membership_verified=True, no_membership_verified=free,
                          same_account_verified=same, play_state=state)
        print(json.dumps(asdict(result), indent=2))
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled; no diagnosis generated.")


if __name__ == "__main__":
    main()
