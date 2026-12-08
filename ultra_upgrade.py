"""Local review helpers; no subscription API, billing, or account access."""
from datetime import date
import re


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
