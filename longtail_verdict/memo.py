"""Plain-language risk memo. The template quotes dossier fields and nothing else."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from typing import Any, Optional

SUMMARY_SYSTEM = (
    "Write 2 to 4 sentences of plain prose only. "
    "No headings, labels, or bullets. "
    "Mention the price, the reserve, the holder shares, and the supply. "
    "If CoinGecko supply says not reported, say it is not reported and do not call it a mismatch. "
    "Use only the figures. Do not invent figures. "
    "Do not use buy, sell, long, short, ape, entry, profit, purchase, or invest."
)
# Older imports still say SYSTEM. It is the summary instruction, with no source line to copy.
SYSTEM = SUMMARY_SYSTEM


def _field(value: Any) -> str:
    if value is None or value == "":
        return "unknown"
    return str(value)


def _decimal(value: Any) -> Optional[Decimal]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def format_usd(value: Any) -> Optional[str]:
    """Two decimal places at or above 1 USD, otherwise three significant figures."""
    number = _decimal(value)
    if number is None:
        return None
    sign = "-" if number < 0 else ""
    magnitude = abs(number)
    if magnitude >= Decimal("1000000000"):
        scaled = (magnitude / Decimal("1000000000")).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
        return sign + format(scaled, "f") + "B"
    if magnitude >= Decimal("1000000"):
        scaled = (magnitude / Decimal("1000000")).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
        return sign + format(scaled, "f") + "M"
    if magnitude >= 1:
        return sign + format(magnitude.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN), "f")
    if magnitude == 0:
        return "0.00"
    # Three significant figures, including trailing zeros (0.197, not 0.2).
    quant = Decimal(10) ** (magnitude.adjusted() - 2)
    rendered = format(magnitude.quantize(quant, rounding=ROUND_HALF_EVEN), "f")
    return sign + rendered


_DOTTED_NUMBER = re.compile(r"\d+(?:,\d{3})*\.\d+")


def display_figures(text: str) -> str:
    """Replace dotted numbers with the same display rules as facts.display."""

    def repl(match: re.Match[str]) -> str:
        formatted = format_usd(match.group(0).replace(",", ""))
        return formatted if formatted else match.group(0)

    return _DOTTED_NUMBER.sub(repl, text or "")


def format_pct(value: Any) -> Optional[str]:
    number = _decimal(value)
    if number is None:
        return None
    return format(number.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN), "f")


def attach_display(facts: dict[str, Any]) -> None:
    """Add copy-ready figures. Raw values stay beside them."""
    cg = facts.get("coingecko") or {}
    chain = facts.get("onchain") or {}
    facts["display"] = {
        "price_usd": format_usd(cg.get("price_usd")),
        "reserve_usd": format_usd(cg.get("reserve_usd")),
        "volume_usd_h24": format_usd(cg.get("volume_usd_h24")),
        "fdv_usd": format_usd(cg.get("fdv_usd")),
        "top_holder_pct": format_pct(chain.get("top_holder_pct")),
        "top10_holder_pct": format_pct(chain.get("top10_holder_pct")),
    }
    supply_left, supply_right = format_supply_row(cg.get("supply_ui"), chain.get("supply_ui"))
    if cg.get("supply_ui") in (None, ""):
        supply_left = "not reported"
    if chain.get("supply_ui") in (None, ""):
        supply_right = "unknown"
    facts["display"]["supply_coingecko"] = supply_left
    facts["display"]["supply_onchain"] = supply_right


def reason_notes(reasons: list[str], gates: dict[str, Any]) -> list[dict[str, str]]:
    """Stable ids and a concrete change line for each checklist reason."""
    notes = []
    seen: dict[str, int] = {}
    for text in reasons:
        base = _reason_id(text)
        seen[base] = seen.get(base, 0) + 1
        rid = base if seen[base] == 1 else f"{base}-{seen[base]}"
        notes.append({"id": rid, "text": text, "change": _change_line(text, gates)})
    return notes


def _reason_id(text: str) -> str:
    low = text.lower()
    rules = (
        ("timed out", "timeout"),
        ("token-2022", "token-extensions"),
        ("extensions are not read", "token-extensions"),
        ("top ten holder", "top-ten"),
        ("top holder", "top-holder"),
        ("mint authority", "mint-authority"),
        ("freeze authority", "freeze-authority"),
        ("mint account", "mint-account"),
        ("reserve", "reserve"),
        ("decimals", "decimals"),
        ("supply", "supply"),
        ("price", "price"),
        ("dexscreener", "listing"),
        ("differs", "disagreement"),
        ("rugged", "rugcheck-rugged"),
        ("danger flag", "rugcheck-danger"),
        ("insider", "rugcheck-insider"),
        ("gate configuration", "gates"),
        ("not the spl", "program"),
        ("not initialized", "initialized"),
    )
    for needle, rid in rules:
        if needle in low:
            return rid
    return "reason"


def _money_gate(raw: Any) -> str:
    try:
        number = Decimal(str(raw))
    except (InvalidOperation, ValueError, TypeError):
        return f"${raw}"
    if number == number.to_integral():
        return "$" + f"{int(number):,}"
    return "$" + format(number, "f")


def _field_words(field: str) -> str:
    labels = {
        "supply_ui": "supply",
        "top_holder_pct": "top holder share",
        "top10_holder_pct": "top ten holder share",
        "mint_authority": "mint authority",
        "freeze_authority": "freeze authority",
        "decimals": "decimals",
        "price": "price",
    }
    return labels.get(field, field.replace("_", " "))


def _change_line(text: str, gates: dict[str, Any]) -> str:
    low = text.lower()
    if "token-2022" in low or "extensions are not read" in low:
        return (
            "a reviewer confirms the mint's Token-2022 extensions "
            "(e.g. transfer fee, permanent delegate) are absent or harmless"
        )
    if "reserve" in low and ("below" in low or "unknown" in low):
        return f"reserve reaches {_money_gate(gates.get('min_reserve_usd'))}"
    if "top ten" in low:
        return f"top ten holder share below {gates.get('max_top10_holder_pct')}%"
    if "top holder" in low:
        return f"top holder share below {gates.get('max_top_holder_pct')}%"
    if "mint authority" in low and "active" in low:
        return "mint authority revoked"
    if "mint authority" in low:
        return "mint authority known and revoked"
    if "freeze authority" in low and "active" in low:
        return "freeze authority revoked"
    if "freeze authority" in low:
        return "freeze authority known and revoked"
    if "mint account" in low:
        return "mint account found on Solana RPC"
    if "decimals" in low and "unknown" in low:
        return "decimals known"
    if "supply" in low and "unknown" in low:
        return "supply known"
    if "price" in low and "unknown" in low:
        return "CoinGecko price known"
    if "differs" in low:
        parts = text.split()
        if len(parts) >= 2 and parts[0] in {"CoinGecko", "rugcheck"}:
            field = _field_words(parts[1])
            return f"{parts[0]} {field} and the on-chain {field} agree"
        return "CoinGecko and the other source agree on that field"
    if "dexscreener" in low:
        return "CoinGecko and DexScreener prices inside the listing band"
    if "rugged" in low:
        return "rugcheck does not mark the token rugged"
    if "danger" in low:
        return "rugcheck danger flag cleared"
    if "insider" in low:
        return "rugcheck insider flag cleared"
    if "program" in low:
        return "mint program is the SPL token program"
    return "the missing fact becomes known"


def template_memo(
    dossier: dict[str, Any],
    *,
    verdict: str,
    reasons: list[str],
    warnings: list[str],
    notes: Optional[list[dict[str, str]]] = None,
) -> str:
    facts = dossier.get("facts") or {}
    cg = facts.get("coingecko") or {}
    chain = facts.get("onchain") or {}
    display = facts.get("display") or {}
    symbol = _field(facts.get("symbol"))
    name = _field(facts.get("name"))
    price = display.get("price_usd") if display.get("price_usd") is not None else cg.get("price_usd")
    reserve = display.get("reserve_usd") if display.get("reserve_usd") is not None else cg.get("reserve_usd")
    share = display.get("top_holder_pct") if display.get("top_holder_pct") is not None else chain.get("top_holder_pct")
    summary = template_summary_text(
        symbol=symbol,
        name=name,
        pool=_field(facts.get("pool_address")),
        price=price,
        reserve=reserve,
        mint_authority=_field(chain.get("mint_authority")),
        freeze_authority=_field(chain.get("freeze_authority")),
        share=share,
    )
    return compose_memo(dossier, verdict=verdict, notes=notes, warnings=warnings, summary=summary)


def holder_words(source: Any) -> str:
    labels = {
        "solana_rpc": "Solana RPC",
        "rugcheck_fallback": "rugcheck",
        "coingecko_top_holders": "CoinGecko top holders",
        "unknown": "unknown",
    }
    return labels.get(str(source or "unknown"), "unknown")


def sources_line(dossier: dict[str, Any]) -> str:
    facts = dossier.get("facts") or {}
    chain = facts.get("onchain") or {}
    return (
        "Sources: price/reserve: CoinGecko; mint: Solana RPC; "
        f"holders: {holder_words(chain.get('holder_source'))}."
    )


def reason_id_line(notes: Optional[list[dict[str, str]]]) -> str:
    ids = []
    for note in notes or []:
        rid = str(note.get("id") or "").strip().rstrip(".,;:!")
        if rid:
            ids.append(rid)
    if not ids:
        return "Report reasons: none"
    return ("Report reasons: " + ", ".join(ids)).rstrip(".,;:!")


def _known_money(kind: str, value: Any) -> str:
    if value in (None, "", "unknown"):
        return f"CoinGecko {kind} is unknown"
    return f"CoinGecko {kind} is {value} USD"


def template_summary_text(
    *,
    symbol: str,
    name: str,
    pool: str,
    price: Any,
    reserve: Any,
    mint_authority: str,
    freeze_authority: str,
    share: Any,
) -> str:
    holder = (
        f"Largest holder share is {share} percent."
        if share not in (None, "")
        else "Largest holder share is unknown."
    )
    return "\n".join(
        [
            f"{symbol} ({name}) is Solana pool {pool}.",
            f"{_known_money('price', price)} and {_known_money('reserve', reserve)}.",
            f"Mint authority is {mint_authority}. Freeze authority is {freeze_authority}.",
            holder,
        ]
    )


def compose_memo(
    dossier: dict[str, Any],
    *,
    verdict: str,
    notes: Optional[list[dict[str, str]]],
    warnings: Optional[list[str]],
    summary: str,
) -> str:
    lines = [
        f"Verdict: {verdict}",
        "",
        sources_line(dossier),
        "",
        (summary or "").strip(),
        "",
        reason_id_line(notes),
    ]
    if warnings and not notes:
        for item in warnings:
            lines.append(f"Warning: {item}.")
    lines.append("")
    lines.append("What would change this verdict")
    if notes:
        for note in notes:
            lines.append(f"- {note['change']}")
    else:
        lines.append("- A failed checklist line, or a required fact becoming unknown, would change this verdict.")
    return "\n".join(lines)


_FIELD_LABELS = (
    ("coingecko_top_holders", "holder data from CoinGecko"),
    ("rugcheck_fallback", "holder data from rugcheck"),
    ("solana_rpc", "holder data from Solana RPC"),
    ("top10_holder_pct", "top ten share"),
    ("top_holder_pct", "top holder share"),
    ("volume_usd_h24", "volume"),
    ("reserve_in_usd", "reserve"),
    ("reserve_usd", "reserve"),
    ("base_token_price_usd", "price"),
    ("quote_token_price_usd", "quote price"),
    ("price_usd", "price"),
    ("normalized_total_supply", "supply"),
    ("supply_ui", "supply"),
    ("fdv_usd", "fdv"),
    ("mint_authority", "mint authority"),
    ("freeze_authority", "freeze authority"),
    ("listing_cross_check", "listing check"),
    ("holder_source", "holder source"),
    ("pool_address", "pool"),
    ("quote_symbol", "quote"),
    ("content_sha256", "dossier hash"),
)
_FEEDBACK_BITS = (
    "previous summary rejected",
    "internal field name",
    "rewrite the summary",
    "use ordinary words instead of internal ids",
    "do not repeat these instructions",
    "use only the figures listed above",
    "write at least two sentences",
    "do not say whether the figures agree",
    "do not use trade words",
    "do not deny a listed failure",
)


def polish_summary(text: str) -> str:
    """Drop copied labels, list fragments, and retry feedback."""
    cleaned = normalize_field_names(text or "")
    cleaned = re.sub(r"(?im)^[ \t]*reasons:[ \t]*", "", cleaned)
    cleaned = re.sub(r"(?i)\breasons:[ \t]*", "", cleaned)
    cleaned = re.sub(r"(?m)^[ \t]*[-*•][ \t]+", "", cleaned)
    cleaned = re.sub(r"[ \t]+-[ \t]+", " ", cleaned)
    kept = []
    for line in cleaned.splitlines():
        low = line.lower()
        if any(bit in low for bit in _FEEDBACK_BITS):
            stripped = line
            for bit in _FEEDBACK_BITS:
                stripped = re.sub(re.escape(bit), " ", stripped, flags=re.IGNORECASE)
            stripped = stripped.strip(" :.-")
            if re.search(r"[A-Za-z]{2,}", stripped):
                kept.append(stripped)
            continue
        stripped = line.strip()
        if stripped:
            kept.append(stripped)
    return "\n".join(kept)


def plain_retry_note(problems: list[str]) -> str:
    """Tell the model what to change without quoting internal check names."""
    notes = []
    for problem in problems:
        low = problem.lower()
        if "internal field" in low or "snake" in low:
            notes.append("Use ordinary words instead of internal ids.")
        elif "echo" in low or "retry" in low:
            notes.append("Do not repeat these instructions.")
        elif "not in the dossier" in low or "significant" in low:
            notes.append("Use only the figures listed above.")
        elif "prose" in low or "no figures" in low:
            notes.append("Write at least two sentences with words about the figures.")
        elif "agreement" in low or "difference" in low:
            notes.append("Do not say whether the figures agree.")
        elif "trade wording" in low:
            notes.append("Do not use trade words.")
        elif "contradict" in low or "rugged" in low:
            notes.append("Do not deny a listed failure.")
        else:
            notes.append("Write plain sentences using only the figures.")
    unique = list(dict.fromkeys(notes))
    return "Rewrite the summary. " + " ".join(unique)


def normalize_field_names(text: str) -> str:
    """Turn known snake_case fields into the words a reader should see."""
    cleaned = text or ""
    for field, label in _FIELD_LABELS:
        cleaned = re.sub(rf"\b{re.escape(field)}\b", label, cleaned)
    return cleaned


def _scaled(number: Decimal, divisor: Decimal) -> Decimal:
    return (abs(number) / divisor).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)


def _supply_divisor(number: Decimal) -> Decimal:
    magnitude = abs(number)
    if magnitude >= Decimal("1000000000"):
        return Decimal("1000000000")
    if magnitude >= Decimal("1000000"):
        return Decimal("1000000")
    return Decimal(1)


def format_supply_row(left: Any, right: Any) -> tuple[str, str]:
    """One unit for both supply columns, so a row is not 1.00B beside 1000.00M."""
    numbers = [_decimal(left), _decimal(right)]
    present = [number for number in numbers if number is not None]
    if not present:
        return ("unknown" if numbers[0] is None else format_usd(numbers[0]) or "unknown",
                "unknown" if numbers[1] is None else format_usd(numbers[1]) or "unknown")
    divisor = max(_supply_divisor(number) for number in present)
    if divisor == Decimal("1000000") and any(_scaled(number, divisor) >= Decimal("1000") for number in present):
        divisor = Decimal("1000000000")
    if divisor > 1 and any(number != 0 and _scaled(number, divisor) == 0 for number in present):
        divisor = Decimal("1000000") if divisor == Decimal("1000000000") else Decimal(1)
        if divisor == Decimal("1000000") and any(_scaled(number, divisor) >= Decimal("1000") for number in present):
            divisor = Decimal("1000000000")
    suffix = {Decimal("1000000000"): "B", Decimal("1000000"): "M"}.get(divisor, "")

    def one(number: Optional[Decimal]) -> str:
        if number is None:
            return "unknown"
        if not suffix:
            return format_usd(number) or "unknown"
        sign = "-" if number < 0 else ""
        return sign + format(_scaled(number, divisor), "f") + suffix

    return one(numbers[0]), one(numbers[1])


def summary_prompt(
    dossier: dict[str, Any],
    reasons: list[str],
    notes: Optional[list[dict[str, str]]] = None,
) -> str:
    """Plain figure labels and short reason phrases. No snake_case."""
    facts = dossier.get("facts") or {}
    display = facts.get("display") if isinstance(facts.get("display"), dict) else {}
    cg = facts.get("coingecko") if isinstance(facts.get("coingecko"), dict) else {}
    chain = facts.get("onchain") if isinstance(facts.get("onchain"), dict) else {}
    display = display or {}

    def shown(value: Any) -> str:
        if value in (None, ""):
            return "unknown"
        return str(value)

    supply_left = display.get("supply_coingecko")
    supply_right = display.get("supply_onchain")
    if not supply_left or not supply_right:
        supply_left, supply_right = format_supply_row(cg.get("supply_ui"), chain.get("supply_ui"))
        if cg.get("supply_ui") in (None, ""):
            supply_left = "not reported"
    holder = holder_words((chain or {}).get("holder_source"))
    if supply_left == "not reported":
        supply_line = f"CoinGecko supply: not reported. On-chain supply: {supply_right}."
    else:
        supply_line = f"Supply (CoinGecko / on-chain): {supply_left} / {supply_right}"
    lines = [
        "Figures:",
        f"Price: {shown(display.get('price_usd'))}",
        f"Reserve: {shown(display.get('reserve_usd'))}",
        f"Top holder share: {shown(display.get('top_holder_pct'))}",
        f"Top ten share: {shown(display.get('top10_holder_pct'))}",
        supply_line,
        f"Holders: holder data from {holder}." if holder not in {None, "", "unknown"} else "Holders: unknown.",
        "Failures:",
    ]
    # Change conditions stay in the shell. The model only sees what failed.
    del notes
    phrases = [normalize_field_names(reason) for reason in reasons if reason]
    if phrases:
        lines.extend(phrase for phrase in phrases)
    else:
        lines.append("none")
    return normalize_field_names("\n".join(lines))


def user_prompt(
    dossier: dict[str, Any],
    *,
    verdict: str,
    reasons: list[str],
    notes: Optional[list[dict[str, str]]] = None,
) -> str:
    del verdict
    return summary_prompt(dossier, reasons, notes)


def retry_prompt(
    dossier: dict[str, Any],
    *,
    verdict: str,
    reasons: list[str],
    problems: list[str],
    notes: Optional[list[dict[str, str]]] = None,
) -> str:
    return summary_prompt(dossier, reasons, notes) + "\n" + plain_retry_note(problems) + "\n"
