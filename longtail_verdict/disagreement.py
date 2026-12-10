"""Compare CoinGecko facts with on-chain facts. Unknown stays incomplete."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from typing import Any, Optional


def _dec(value: Any) -> Optional[Decimal]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _text(value: Any) -> Optional[str]:
    if value is None:
        return None
    return str(value)


def _row(field: str, left: Any, right: Any, status: str) -> dict[str, Any]:
    return {
        "field": field,
        "coingecko": _text(left),
        "onchain": _text(right),
        "status": status,
    }


def _numeric(field: str, left: Any, right: Any, tolerance: Decimal, *, relative: bool) -> dict[str, Any]:
    a = _dec(left)
    b = _dec(right)
    if a is None or b is None:
        return _row(field, left, right, "incomplete")
    if relative:
        base = max(abs(a), abs(b))
        gap = Decimal(0) if base == 0 else abs(a - b) / base
        status = "agree" if gap <= tolerance else "differ"
        row = _row(field, left, right, status)
        row["comparison"] = "relative"
        row["tolerance"] = format(tolerance, "f")
        return row
    status = "agree" if abs(a - b) <= tolerance else "differ"
    return _row(field, left, right, status)


def _label(field: str, left: Any, right: Any) -> dict[str, Any]:
    if left in (None, "unknown") or right in (None, "unknown"):
        return _row(field, left, right, "incomplete")
    return _row(field, left, right, "agree" if left == right else "differ")


def compare(facts: dict[str, Any], gates: dict[str, str]) -> list[dict[str, Any]]:
    cg = facts.get("coingecko") or {}
    chain = facts.get("onchain") or {}
    supply_tol = _dec(gates.get("supply_rel_tolerance")) or Decimal("0.01")
    holder_tol = _dec(gates.get("holder_pct_tolerance")) or Decimal("2")
    rows = [
        _numeric("decimals", cg.get("decimals"), chain.get("decimals"), Decimal(0), relative=False),
        _numeric("supply_ui", cg.get("supply_ui"), chain.get("supply_ui"), supply_tol, relative=True),
        _label("mint_authority", cg.get("mint_authority"), chain.get("mint_authority")),
        _label("freeze_authority", cg.get("freeze_authority"), chain.get("freeze_authority")),
        _numeric(
            "top_holder_pct",
            cg.get("top_holder_pct"),
            chain.get("top_holder_pct"),
            holder_tol,
            relative=False,
        ),
    ]
    return rows


def listing_cross_check(cg_price: Any, dex_price: Any, *, block_line: str) -> dict[str, Any]:
    """CoinGecko versus DexScreener. This is not an on-chain comparison."""
    left = _dec(cg_price)
    right = _dec(dex_price)
    line = _dec(block_line) or Decimal("0.25")
    if left is None and right is None:
        status = "unavailable"
        gap = None
    elif left is None or right is None:
        status = "incomplete"
        gap = None
    else:
        base = max(abs(left), abs(right))
        gap_dec = Decimal(0) if base == 0 else abs(left - right) / base
        gap = _short_decimal(gap_dec)
        status = "differ" if gap_dec > line else "within_band"
    return {
        "coingecko_price_usd": _text(cg_price),
        "dexscreener_price_usd": _text(dex_price),
        "relative_gap": gap,
        "block_line": str(line),
        "status": status,
    }


def _short_decimal(number: Decimal) -> str:
    """Four decimal places, so a ratio is never a 60-digit float in the brief."""
    rendered = format(number.quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN), "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered or "0"


def differs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in rows if row.get("status") == "differ"]
