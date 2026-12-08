"""Existing Pro -> Ultra upgrade helpers (CHARGE_FULL_PRICE) and date review.

Supports two workflows:
1. Local calendar review helpers (``days_until``, ``review_dates``) for dates
   the user observes in Google's own UI.
2. Play Billing prorated upgrade (``--scan`` and ``--approve``) using
   ``FridaBridge.query_purchases()`` (``BillingClient.queryPurchasesAsync``)
   and ``SubscriptionUpdateParams`` with ``replacementMode = 5``
   (``CHARGE_FULL_PRICE``).

Scan opens no checkout. Launch verifies the active Google Play account and
device, re-queries the active auto-renewing Pro subscription and live Ultra
monthly offer, and refuses to launch if anything changed since review. No
automatic Subscribe tap is ever performed. Purchase tokens are never printed.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import hashlib
import json
import re
import sys

from device_diagnostics import locate_adb, play_store_major_version
from pro_trial_stack import _close_blocking_apps, _open_bridge
from sku_catalog import CATALOG
from sku_check_core import SKU_RE
from ultra_checkout import ULTRA_LABELS, _ensure_pinned_frida, _safe_offer, phases

WITH_TIME_PRORATION = 1
CHARGE_PRORATED_PRICE = 2
WITHOUT_PRORATION = 3
CHARGE_FULL_PRICE = 5
DEFERRED = 6
MIN_PLAY_STORE_MAJOR = 45

UPGRADE_SCAN = "EPLUS_UPGRADE_SCAN:"
UPGRADE_LAUNCHED = "EPLUS_UPGRADE_LAUNCHED"
UPGRADE_CHANGED = "EPLUS_UPGRADE_CHANGED"

_ACCOUNT_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_SERIAL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,89}")
_DIGEST_RE = re.compile(r"[0-9a-f]{64}")

_PLAN_A_NON_PRO = frozenset({CATALOG.plan_a_base, CATALOG.plan_a_gmail_addon})
_ULTRA_SKUS = frozenset({
    *ULTRA_LABELS,
    *(sku for skus in CATALOG.legacy_queries.values() for sku in skus),
})

BILLING_CODES = {
    1: "SERVICE_UNAVAILABLE (Google Play billing service disconnected)",
    2: "FEATURE_NOT_SUPPORTED (Play Store version does not support plan changes)",
    3: "BILLING_UNAVAILABLE (payment method or account billing eligibility issue)",
    4: "ITEM_UNAVAILABLE (target Ultra plan is unavailable in this region)",
    5: "DEVELOPER_ERROR (offer or existing subscription token rejected by Google Play)",
    6: "ERROR (subscription state rejected; confirm auto-renew is enabled in Google Play)",
    7: "ITEM_ALREADY_OWNED (this Ultra plan is already active)",
    8: "ITEM_NOT_OWNED (existing Pro subscription is no longer active)",
}

UPGRADE_WARNING = (
    "Refunds are not guaranteed. PAID Ultra upgrade (CHARGE_FULL_PRICE). "
    "Google Play charges the full monthly Ultra price today and determines any "
    "prorated extension of your next charge date. Do not assume guaranteed "
    "conversion days; confirm the Next charge date in Google Play before tapping Subscribe."
)

UPGRADE_AFTER_LAUNCH = (
    "Upgrade checkout is open on Android; nothing is confirmed yet. "
    "Check that the target plan is Ultra, verify today's charge, and confirm that "
    "the Next charge date is extended beyond 1 month as expected. If it only adds "
    "1 month or shows an error, press Back without subscribing. Tap Subscribe "
    "yourself only if the terms match, then verify in Google One."
)

REPLACEMENT_MODES: dict[int, tuple[str, str, str]] = {
    CHARGE_FULL_PRICE: (
        "CHARGE_FULL_PRICE",
        "Full Ultra price today; Play determines converted days",
        UPGRADE_WARNING,
    ),
    WITH_TIME_PRORATION: (
        "WITH_TIME_PRORATION",
        "Convert remaining value into Ultra time (experimental)",
        "Refunds are not guaranteed. EXPERIMENTAL mode WITH_TIME_PRORATION (1). "
        "Google Play converts remaining subscription value into time when supported, "
        "may reject trial or mismatched switches (code=5), and determines today's "
        "charge and renewal date. Confirm all terms in Google Play before tapping Subscribe.",
    ),
    CHARGE_PRORATED_PRICE: (
        "CHARGE_PRORATED_PRICE",
        "Pay upgrade price difference; same billing cycle (experimental)",
        "Refunds are not guaranteed. EXPERIMENTAL mode CHARGE_PRORATED_PRICE (2). "
        "Google Play supports this mode only for same-cycle upgrades and may charge near "
        "full price or reject mismatched cycles or trials (code=5). Confirm today's charge "
        "and renewal date in Google Play before tapping Subscribe.",
    ),
    WITHOUT_PRORATION: (
        "WITHOUT_PRORATION",
        "Immediate switch; keep next renewal date (experimental)",
        "Refunds are not guaranteed. EXPERIMENTAL mode WITHOUT_PRORATION (3). "
        "Google Play often restricts this mode on large price upgrades or active trials "
        "(code=5) and decides whether any charge applies today. Confirm today's charge and "
        "Next charge date in Google Play before tapping Subscribe.",
    ),
    DEFERRED: (
        "DEFERRED",
        "Switch only when current Pro period ends (experimental)",
        "Refunds are not guaranteed. EXPERIMENTAL mode DEFERRED (6). "
        "Even if accepted, Ultra does not activate until your current Pro period ends and "
        "Play may reject cross-period deferred switches (code=5). Confirm effective date "
        "and price in Google Play before tapping Subscribe.",
    ),
}


def validate_replacement_mode(mode: object) -> int:
    """Validate an explicit Play Billing SubscriptionUpdateParams replacement mode."""
    if type(mode) is not int or mode not in REPLACEMENT_MODES:
        raise ValueError(f"Unsupported replacement mode: {mode!r}")
    return mode


def replacement_mode_label(mode: int) -> str:
    """Format one replacement mode choice for CLI/TUI selection."""
    validated = validate_replacement_mode(mode)
    name, summary, _ = REPLACEMENT_MODES[validated]
    return f"{name} ({validated}) · {summary}"


def days_until(value: str, today: date | None = None) -> int:
    """Calculate calendar days to a date observed in Google's own UI."""
    value = value.strip()
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Use YYYY-MM-DD.")
    try:
        end = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Enter a valid calendar date.") from exc
    return (end - (today if today is not None else date.today())).days


def review_dates(pro_end: str, next_charge: str = "", *, today: date | None = None) -> tuple[int, int | None]:
    """Return observed remaining days and optional quoted days, not a conversion estimate."""
    today = today if today is not None else date.today()
    remaining = days_until(pro_end, today)
    if remaining <= 0:
        raise ValueError("Pro end date must be in the future. Verify your current subscription.")
    quoted = days_until(next_charge, today) if next_charge.strip() else None
    if quoted is not None and quoted < 0:
        raise ValueError("The quoted next charge date cannot be in the past.")
    return remaining, quoted


def _purchase_date(purchase_time: object) -> str:
    if isinstance(purchase_time, bool):
        return ""
    try:
        millis = int(purchase_time)
    except (TypeError, ValueError):
        return ""
    if millis <= 0:
        return ""
    try:
        return datetime.fromtimestamp(millis / 1000.0, tz=timezone.utc).date().isoformat()
    except (OSError, OverflowError, ValueError):
        return ""


def _primary_product(products: list[str]) -> str:
    return next((p for p in products if p not in _PLAN_A_NON_PRO), products[0])


def select_upgrade_sources(purchases: object) -> list[dict]:
    """Extract Google One subscriptions from Play Billing queryPurchases rows.

    Only purchased rows (``purchaseState == 1``) with a non-empty token and
    valid Google One SKUs are returned. Pure Plan A base/addon bundles are
    skipped. Existing Ultra subscriptions are flagged with ``already_ultra`` so
    the dashboard can explain why an upgrade is unavailable. Purchase tokens
    remain strictly internal and are omitted by ``public_scan_payload``.
    """
    if not isinstance(purchases, list):
        return []
    sources: list[dict] = []
    for row in purchases:
        if not isinstance(row, dict):
            continue
        if row.get("purchaseState") != 1:
            continue
        token = row.get("purchaseToken")
        if not isinstance(token, str) or not token:
            continue
        raw_products = row.get("products")
        if (not isinstance(raw_products, list) or not raw_products
                or not all(isinstance(p, str) and SKU_RE.fullmatch(p) for p in raw_products)):
            continue
        products = list(raw_products)
        if set(products) <= _PLAN_A_NON_PRO:
            continue
        already_ultra = any(p in _ULTRA_SKUS for p in products)
        auto_renewing = row.get("autoRenewing")
        if already_ultra:
            eligible, reason = False, "already_ultra"
        elif auto_renewing is True:
            eligible, reason = True, ""
        elif auto_renewing is False:
            eligible, reason = False, "auto_renew_off"
        else:
            eligible, reason = False, "auto_renew_unknown"
        sources.append({
            "source_product": _primary_product(products),
            "products": products,
            "purchaseToken": token,
            "auto_renewing": auto_renewing if isinstance(auto_renewing, bool) else None,
            "eligible": eligible,
            "reason": reason,
            "purchased_at": _purchase_date(row.get("purchaseTime")),
        })
    return sources


def select_ultra_quotes(offers: object, products: tuple[str, ...] | None = None) -> list[dict]:
    """Return the first regular monthly (P1M) paid offer for each requested Ultra SKU."""
    if not isinstance(offers, list):
        return []
    targets = tuple(products) if products is not None else tuple(ULTRA_LABELS)
    quotes: list[dict] = []
    for product in targets:
        if product not in ULTRA_LABELS:
            continue
        for row in offers:
            safe = _safe_offer(row)
            if safe is None or safe["product"] != product:
                continue
            price_phases = safe["phases"]
            if len(price_phases) == 1 and price_phases[0]["period"] == "P1M" and price_phases[0]["micros"] > 0:
                quotes.append({**safe, "label": ULTRA_LABELS[product]})
                break
    return quotes


def _public_source(source: dict) -> dict:
    return {
        "source_product": source["source_product"],
        "products": list(source["products"]),
        "auto_renewing": source["auto_renewing"],
        "eligible": bool(source["eligible"]),
        "reason": source["reason"],
        "purchased_at": source["purchased_at"],
    }


def _public_ultra(ultra_row: dict) -> dict:
    return {
        "product": ultra_row["product"],
        "label": ULTRA_LABELS[ultra_row["product"]],
        "offer": ultra_row["id"],
        "phases": ultra_row["phases"],
    }


def public_scan_payload(sources: list[dict], ultra_offers: list[dict], *,
                        play_store_warning: str = "") -> dict:
    """Build a token-free public payload for dashboard review."""
    return {
        "sources": [_public_source(row) for row in sources],
        "ultra_offers": [_public_ultra(row) for row in ultra_offers],
        "play_store_warning": str(play_store_warning or "")[:200],
    }


def upgrade_approval_digest(source_products: list[str], ultra_offer: dict,
                            replacement_mode: int = CHARGE_FULL_PRICE) -> str:
    """Bind user review to the exact source Pro products, Ultra offer, and replacement mode."""
    mode = validate_replacement_mode(replacement_mode)
    canonical: dict[str, object] = {
        "source_products": list(source_products),
        "ultra_offer": {
            "product": ultra_offer["product"],
            "offer": ultra_offer["offer"],
            "phases": ultra_offer["phases"],
        },
    }
    if mode != CHARGE_FULL_PRICE:
        canonical["replacement_mode"] = mode
    encoded = json.dumps(canonical, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _validate_public_source(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None
    source_product = raw.get("source_product")
    products = raw.get("products")
    if (not isinstance(source_product, str) or not SKU_RE.fullmatch(source_product)
            or not isinstance(products, list) or not 1 <= len(products) <= 10
            or not all(isinstance(p, str) and SKU_RE.fullmatch(p) for p in products)
            or source_product not in products):
        return None
    auto_renewing = raw.get("auto_renewing")
    if auto_renewing is not None and type(auto_renewing) is not bool:
        return None
    eligible = raw.get("eligible")
    if type(eligible) is not bool:
        return None
    reason = raw.get("reason")
    if reason not in ("", "already_ultra", "auto_renew_off", "auto_renew_unknown"):
        return None
    purchased_at = raw.get("purchased_at", "")
    if not isinstance(purchased_at, str) or (purchased_at and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", purchased_at)):
        return None
    return {
        "source_product": source_product,
        "products": list(products),
        "auto_renewing": auto_renewing,
        "eligible": eligible,
        "reason": reason,
        "purchased_at": purchased_at,
    }


def _validate_public_ultra(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None
    product = raw.get("product")
    offer = raw.get("offer")
    if product not in ULTRA_LABELS or not isinstance(offer, str) or not offer or len(offer) > 80 or any(ord(c) < 32 for c in offer):
        return None
    try:
        price_phases = phases(raw)
    except (ValueError, TypeError, AttributeError):
        return None
    if len(price_phases) != 1 or price_phases[0]["period"] != "P1M" or price_phases[0]["micros"] <= 0:
        return None
    return {
        "product": product,
        "label": ULTRA_LABELS[product],
        "offer": offer,
        "phases": price_phases,
    }


def parse_upgrade_scan(output: str) -> dict | None:
    """Strictly parse untrusted subprocess scan output; ``None`` means invalid."""
    for line in reversed(str(output).splitlines()):
        if not line.startswith(UPGRADE_SCAN):
            continue
        try:
            data = json.loads(line[len(UPGRADE_SCAN):])
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        raw_sources = data.get("sources")
        raw_offers = data.get("ultra_offers")
        if (not isinstance(raw_sources, list) or len(raw_sources) > 20
                or not isinstance(raw_offers, list) or len(raw_offers) > len(ULTRA_LABELS)):
            return None
        sources = []
        for entry in raw_sources:
            parsed = _validate_public_source(entry)
            if parsed is None:
                return None
            sources.append(parsed)
        ultra_offers = []
        seen_ultra: set[str] = set()
        for entry in raw_offers:
            parsed = _validate_public_ultra(entry)
            if parsed is None or parsed["product"] in seen_ultra:
                return None
            seen_ultra.add(parsed["product"])
            ultra_offers.append(parsed)
        warning = data.get("play_store_warning", "")
        if not isinstance(warning, str) or len(warning) > 200 or any(ord(c) < 32 for c in warning):
            return None
        return {
            "sources": sources,
            "ultra_offers": ultra_offers,
            "play_store_warning": warning,
        }
    return None


def build_upgrade_launch_message(source_purchase: dict, ultra_offer: dict,
                                 replacement_mode: int = CHARGE_FULL_PRICE) -> dict:
    """Build a SubscriptionUpdateParams launch message for the selected replacement mode."""
    mode = validate_replacement_mode(replacement_mode)
    return {
        "action": "launch",
        "stage": "pro-to-ultra-upgrade",
        "oldToken": source_purchase["purchaseToken"],
        "replacementMode": mode,
        "items": [{
            "product": ultra_offer["product"],
            "offerToken": ultra_offer["token"],
            "keep": False,
        }],
        "expectedProducts": [ultra_offer["product"]],
    }


def upgrade_review_text(source: dict, ultra_offer: dict, account: str, *,
                        play_store_warning: str = "",
                        replacement_mode: int = CHARGE_FULL_PRICE) -> str:
    """Format a concise confirmation summary for the upgrade review modal."""
    mode = validate_replacement_mode(replacement_mode)
    mode_name, mode_summary, warning = REPLACEMENT_MODES[mode]
    price = ultra_offer["phases"][0]
    source_desc = ", ".join(source["products"])
    purchased = f" (purchased {source['purchased_at']})" if source.get("purchased_at") else ""
    charge_line = (
        f"Due today: {price['formatted']} ({price['currency']}). Confirm the Next charge date in Google Play."
        if mode == CHARGE_FULL_PRICE
        else "Today's charge and Next charge date are determined by Google Play (it may reject this mode with code=5)."
    )
    lines = [
        warning,
        f"Account: {account}",
        f"Existing Pro: {source_desc}{purchased} · auto-renewing enabled",
        f"Target Ultra {ultra_offer['label']} ({ultra_offer['product']}): {price['formatted']} ({price['currency']}) / month",
        f"Replacement mode: {mode_name} ({mode}) — {mode_summary}",
        charge_line,
    ]
    if play_store_warning:
        lines.append(f"Play Store notice: {play_store_warning}")
    lines.append("Continue only opens Google Play checkout; no automatic Subscribe tap occurs.")
    return "\n".join(lines)


def _safe_play_store_warning(serial: str, *, adb_locator=locate_adb,
                             version_reader=play_store_major_version) -> str:
    try:
        adb = adb_locator()
        if not adb:
            return ""
        major, version_name = version_reader(adb, serial)
        if major is not None and major < MIN_PLAY_STORE_MAJOR:
            return (
                f"Google Play Store {version_name} is older than {MIN_PLAY_STORE_MAJOR}.x; "
                "update Play Store if checkout fails with DF-DFERH-01."
            )
    except Exception:
        return ""
    return ""


def run(serial: str, account: str, *, product: str | None = None,
        source_product: str | None = None, approved: str | None = None,
        replacement_mode: int = CHARGE_FULL_PRICE,
        bridge_factory=_open_bridge, prepare=None,
        play_version_reader=None) -> int:
    """Scan existing Pro subscriptions / Ultra prices, or launch approved Pro -> Ultra upgrade."""
    if not _SERIAL_RE.fullmatch(serial) or not _ACCOUNT_RE.fullmatch(account):
        print("[X] A valid Android device and Google Play account are required.")
        return 1
    try:
        mode = validate_replacement_mode(replacement_mode)
    except ValueError:
        print("[X] Selected replacement mode is invalid.")
        return 1
    if approved is not None:
        if (product not in ULTRA_LABELS
                or not isinstance(source_product, str) or not SKU_RE.fullmatch(source_product)
                or not isinstance(approved, str) or not _DIGEST_RE.fullmatch(approved)):
            print("[X] Approved upgrade launch requires a valid source Pro SKU, target Ultra SKU and review digest.")
            return 1
    elif product is not None and product not in ULTRA_LABELS:
        print("[X] Selected Ultra target plan is invalid.")
        return 1

    try:
        if bridge_factory is _open_bridge:
            _ensure_pinned_frida()
        if prepare:
            prepare(serial)
        play_warning = (
            play_version_reader(serial) if play_version_reader is not None
            else _safe_play_store_warning(serial)
        ) if approved is None else ""
        query_targets = [product] if (approved is not None and product) else list(ULTRA_LABELS)
        with bridge_factory(serial, account) as bridge:
            purchases = bridge.query_purchases()
            offers = bridge.query(query_targets)
            sources = select_upgrade_sources(purchases)
            ultra_offers = select_ultra_quotes(offers, tuple(query_targets))

            if approved is None:
                payload = public_scan_payload(sources, ultra_offers, play_store_warning=play_warning)
                print(UPGRADE_SCAN + json.dumps(payload, ensure_ascii=True))
                return 0

            matching_sources = [
                row for row in sources
                if row["eligible"] and row["source_product"] == source_product
            ]
            if len(matching_sources) != 1 or not ultra_offers:
                print(UPGRADE_CHANGED)
                return 2
            chosen_source = matching_sources[0]
            chosen_ultra = ultra_offers[0]
            if upgrade_approval_digest(chosen_source["products"], _public_ultra(chosen_ultra), mode) != approved:
                print(UPGRADE_CHANGED)
                return 2

            result = bridge.launch(build_upgrade_launch_message(chosen_source, chosen_ultra, mode)) or {}
            raw_code = result.get("code")
            if type(raw_code) not in (int, str) or raw_code not in (0, "0"):
                print("EPLUS_ISSUE:billing_flow_error", flush=True)
                code_int = int(raw_code) if type(raw_code) in (int, str) and re.fullmatch(r"-?[0-9]{1,6}", str(raw_code)) else None
                code_text = str(code_int) if code_int is not None else "unknown"
                detail = BILLING_CODES.get(code_int, "")
                suffix = f" ({detail})" if detail else ""
                print(f"[X] Google Play did not open upgrade checkout (code={code_text}){suffix}.")
                return 1
            print(UPGRADE_LAUNCHED)
            return 0
    except SystemExit as exc:
        if "root" in str(exc).lower():
            print("[X] Android root access is unavailable. Enable root in emulator settings and restart.")
        else:
            print("[X] Android preflight stopped before inspecting subscriptions.")
        return 1
    except Exception as exc:
        name = type(exc).__name__
        if name == "StateError":
            safe_messages = {
                "Google One did not start.",
                "ADB is unavailable.",
                "The selected Android device is no longer connected.",
                "A selected Google Play account and Android device are required.",
                "Could not read the active Google Play account.",
                "Could not verify the active Google Play account.",
                "Play Store is using a different account than the one selected.",
                "Play Store Billing for Google One is bound to a different Google account than the one selected.",
                "Invalid subscription response from the billing service.",
            }
            message = str(exc)
            if re.fullmatch(r"Google Play could not read active subscriptions \(code=-?[0-9]{1,6}\)\.", message):
                pass
            elif message not in safe_messages:
                message = "Subscription or Ultra offer could not be verified. Check Google Play before retrying."
            print(f"[X] {message}")
        elif name == "UserAborted":
            print("[X] The operation was cancelled. Check Google Play before retrying.")
        elif isinstance(exc, RuntimeError) and str(exc) == "Frida 16.5.9 installation failed.":
            print("[X] Frida 16.5.9 could not be installed. Check pip/network or run: python -m pip install frida==16.5.9")
        else:
            print("[X] Subscription or Ultra offer could not be verified.")
        return 1


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description=UPGRADE_WARNING)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--account", required=True)
    parser.add_argument("--product", choices=tuple(ULTRA_LABELS), default=None)
    parser.add_argument("--source-product", default=None)
    parser.add_argument("--replacement-mode", type=int, choices=tuple(REPLACEMENT_MODES), default=CHARGE_FULL_PRICE)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scan", action="store_true")
    mode.add_argument("--approve", metavar="REVIEW_DIGEST")
    args = parser.parse_args(argv)
    if args.approve is not None:
        if args.product not in ULTRA_LABELS or not args.source_product or not SKU_RE.fullmatch(args.source_product):
            parser.error("--approve requires --product and a valid --source-product")
        if not _DIGEST_RE.fullmatch(args.approve):
            parser.error("Invalid review digest")
    return run(
        args.serial, args.account, product=args.product,
        source_product=args.source_product, approved=args.approve,
        replacement_mode=args.replacement_mode,
        prepare=_close_blocking_apps,
    )


if __name__ == "__main__":
    raise SystemExit(main())
