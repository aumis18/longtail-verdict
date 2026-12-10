"""Later price and liquidity checks. A small sample is reported as a small sample."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from typing import Any, Callable, Optional

HORIZONS = (("h24", Decimal(24)), ("h72", Decimal(72)))
COLLAPSE_REMAINING = Decimal("0.2")
HELD_REMAINING = Decimal("0.5")
CAVEAT = (
    "This scoreboard is a small sample. It is not a trading record and it is not evidence of an edge. "
    "READY_FOR_REVIEW is not a recommendation to trade."
)


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _dec(value: Any) -> Optional[Decimal]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _hours(start: datetime, end: datetime) -> Decimal:
    seconds = Decimal(str((end - start).total_seconds()))
    return (seconds / Decimal(3600)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)


def classify_outcome(baseline_price: Any, baseline_reserve: Any, later_price: Any, later_reserve: Any) -> str:
    """collapse if price or reserve is down 80 percent or more. held if both kept at least half."""
    price_base = _dec(baseline_price)
    reserve_base = _dec(baseline_reserve)
    price_later = _dec(later_price)
    reserve_later = _dec(later_reserve)
    if None in {price_base, reserve_base, price_later, reserve_later}:
        return "unknown"
    if price_base <= 0 or reserve_base <= 0:
        return "unknown"
    price_ratio = price_later / price_base
    reserve_ratio = reserve_later / reserve_base
    if price_ratio <= COLLAPSE_REMAINING or reserve_ratio <= COLLAPSE_REMAINING:
        return "collapse"
    if price_ratio >= HELD_REMAINING and reserve_ratio >= HELD_REMAINING:
        return "held"
    return "mixed"


def score_check(verdict: str, outcome: str) -> str:
    if outcome in {"unknown", "mixed"}:
        return "unscored"
    if verdict == "BLOCK" and outcome == "collapse":
        return "hit"
    if verdict == "READY_FOR_REVIEW" and outcome == "held":
        return "hit"
    if verdict == "BLOCK" and outcome == "held":
        return "miss"
    if verdict == "READY_FOR_REVIEW" and outcome == "collapse":
        return "miss"
    return "unscored"


def fill_rechecks(
    rows: list[dict[str, Any]],
    *,
    now: str,
    quote_for: Callable[[str], dict[str, Any]],
) -> list[dict[str, Any]]:
    """Fill empty due horizons. An existing horizon is left as it was recorded."""
    moment = parse_time(now)
    for row in rows:
        row.setdefault("rechecks", {})
        try:
            age = _hours(parse_time(str(row.get("at"))), moment)
        except Exception:
            continue
        due = [name for name, need in HORIZONS if age >= need and name not in row["rechecks"]]
        if not due:
            continue
        quote = quote_for(str(row.get("pool_address") or "")) or {}
        outcome = classify_outcome(row.get("price_usd"), row.get("reserve_usd"), quote.get("price_usd"), quote.get("reserve_usd"))
        score = score_check(str(row.get("verdict") or ""), outcome)
        identity = "|".join(
            [
                str(row.get("verdict_id")),
                str(quote.get("price_usd")),
                str(quote.get("reserve_usd")),
                now,
            ]
        )
        reading_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
        payload = {
            "observed_at": now,
            "observed_age_hours": format(age, "f"),
            "price_usd": quote.get("price_usd"),
            "reserve_usd": quote.get("reserve_usd"),
            "error": quote.get("error"),
            "outcome": outcome,
            "score": score,
            "reading_id": reading_id,
        }
        for name in due:
            row["rechecks"][name] = dict(payload, horizon=name)
    return rows


def summarize(rows: list[dict[str, Any]], *, now: str) -> dict[str, Any]:
    moment = parse_time(now)
    unique: dict[tuple[str, str], str] = {}
    horizon_counts = {name: {"hit": 0, "miss": 0, "unscored": 0, "empty": 0} for name, _ in HORIZONS}
    not_due = 0
    for row in rows:
        rechecks = row.get("rechecks") or {}
        try:
            age = _hours(parse_time(str(row.get("at"))), moment)
        except Exception:
            age = Decimal(0)
        due_any = False
        for name, need in HORIZONS:
            if age < need:
                continue
            due_any = True
            check = rechecks.get(name)
            if not check:
                horizon_counts[name]["empty"] += 1
                continue
            horizon_counts[name][check.get("score") or "unscored"] += 1
            unique[(str(row.get("verdict_id")), str(check.get("reading_id")))] = str(check.get("score") or "unscored")
        if not due_any:
            not_due += 1
    hits = sum(1 for score in unique.values() if score == "hit")
    misses = sum(1 for score in unique.values() if score == "miss")
    unscored = sum(1 for score in unique.values() if score == "unscored")
    scored = hits + misses
    return {
        "generated_at": now,
        "rows": len(rows),
        "not_due": not_due,
        "readings": len(unique),
        "hits": hits,
        "misses": misses,
        "unscored": unscored,
        "scored": scored,
        "horizons": horizon_counts,
        "caveat": CAVEAT,
        "definitions": {
            "hit": "BLOCK later collapsed, or READY_FOR_REVIEW later held",
            "miss": "BLOCK later held, or READY_FOR_REVIEW later collapsed",
            "collapse": "price or reserve fell to 20 percent or less of the logged value",
            "held": "both price and reserve stayed at 50 percent or more of the logged value",
            "unscored": "mixed move, or a later reading was missing",
        },
    }
