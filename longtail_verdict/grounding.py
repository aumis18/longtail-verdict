"""Reject a memo whose numbers are not in the frozen dossier.

A figure is allowed when it equals a dossier value, or when it equals that
value rounded or truncated to the precision the memo actually shows.
Time-window tokens such as h24 and 72h are not figures.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_EVEN
from typing import Any

from longtail_verdict.memo import normalize_field_names

NUMBER_RE = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
TIME_WINDOW_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9])(?:h\d+|m\d+|\d+h)(?![A-Za-z0-9])"
)
HORIZON_PHRASE_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9])(?:24|72)(?=\s*hours?\b)"
)
FORBIDDEN_RE = re.compile(
    r"\b(buy|buys|sell|sells|ape|aping|long|short|entry|moon|profit|purchase|invest|bullish|bearish)\b",
    re.IGNORECASE,
)
INSTRUCTION_RE = re.compile(r"READY_FOR_REVIEW\s+or\s+BLOCK|facts\.display|Do not round", re.IGNORECASE)
RUGGED_DENIAL_RE = re.compile(
    r"(?i)\bno ruggedness\b|\bno rug\b|\bnot rugged\b|\bisn'?t rugged\b|\bis not rugged\b|\bwithout ruggedness\b"
)
INSIDER_DENIAL_RE = re.compile(r"(?i)\bno insiders?\b|\bnot insiders?\b|\bwithout insiders?\b")
DANGER_DENIAL_RE = re.compile(r"(?i)\bno danger\b|\bnot dangerous\b")
CHANGE_HEADING = "What would change this verdict"
SNAKE_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+\b")
NULL_DISPLAY_RE = re.compile(r"from display is null", re.IGNORECASE)
_AGREE_RE = re.compile(r"(?i)\bagree(?:s|d)?\b|\bmatch(?:es|ed)?\b|\bthe same\b|\bno difference\b")
_DIFFER_RE = re.compile(r"(?i)\bdiffer(?:s|ed)?\b|\bdisagree(?:s|d)?\b|\bdoes not match\b|\bdo not match\b|\bmismatch\b")
_FIELD_ALIASES = {
    "supply_ui": ("supply",),
    "top_holder_pct": ("top holder",),
    "top10_holder_pct": ("top ten",),
    "mint_authority": ("mint authority",),
    "freeze_authority": ("freeze authority",),
    "decimals": ("decimals",),
    "price": ("price",),
}


def collect_decimals(node: Any) -> set[Decimal]:
    found: set[Decimal] = set()

    def walk(value: Any) -> None:
        if isinstance(value, bool) or value is None:
            return
        if isinstance(value, int):
            found.add(Decimal(value))
            return
        if isinstance(value, float):
            raise TypeError("dossier contains a binary float")
        if isinstance(value, str):
            for token in _number_tokens(_strip_time_windows(value)):
                try:
                    found.add(Decimal(token.replace(",", "")))
                except InvalidOperation:
                    continue
            return
        if isinstance(value, list):
            for item in value:
                walk(item)
            return
        if isinstance(value, dict):
            for item in value.values():
                walk(item)

    walk(node)
    return found


def _strip_time_windows(text: str) -> str:
    without = TIME_WINDOW_RE.sub(" ", text or "")
    return HORIZON_PHRASE_RE.sub(" ", without)


def _number_tokens(text: str) -> list[str]:
    return NUMBER_RE.findall(text or "")


def significant_digits(token: str) -> int:
    plain = token.replace(",", "")
    if plain.startswith("-"):
        plain = plain[1:]
    if "." in plain:
        whole, frac = plain.split(".", 1)
        if set(whole) <= {"0"}:
            return len(frac.lstrip("0"))
        return len(whole.lstrip("0") + frac)
    stripped = plain.lstrip("0")
    return len(stripped) if stripped else 1


def _scale(token: str) -> int:
    plain = token.replace(",", "")
    if "." not in plain:
        return 0
    return len(plain.split(".", 1)[1])


def _matches_quant(shown: Decimal, quant: Decimal, allowed: set[Decimal]) -> bool:
    for item in allowed:
        if shown == item:
            return True
        if shown == 0 or item == 0:
            continue
        if abs(item.adjusted() - shown.adjusted()) > 1:
            continue
        try:
            if shown == item.quantize(quant, rounding=ROUND_HALF_EVEN):
                return True
            if shown == item.quantize(quant, rounding=ROUND_DOWN):
                return True
        except InvalidOperation:
            continue
    return False


def _matches(shown: Decimal, scale: int, allowed: set[Decimal]) -> bool:
    quant = Decimal(1).scaleb(-scale)
    return _matches_quant(shown, quant, allowed)


def _mask_identity(text: str, dossier: dict[str, Any]) -> str:
    """Drop the token's own name and symbol before the trade-wording check."""
    facts = dossier.get("facts") if isinstance(dossier.get("facts"), dict) else {}
    masked = text or ""
    name = facts.get("name") if isinstance(facts, dict) else None
    symbol = facts.get("symbol") if isinstance(facts, dict) else None
    if isinstance(name, str) and len(name.strip()) >= 2:
        masked = re.sub(re.escape(name.strip()), " ", masked, flags=re.IGNORECASE)
    if isinstance(symbol, str) and len(symbol.strip()) >= 2:
        masked = re.sub(
            rf"(?i)(?<![A-Za-z0-9]){re.escape(symbol.strip())}(?![A-Za-z0-9])",
            " ",
            masked,
        )
    return masked


def _display_texts(dossier: dict[str, Any]) -> list[str]:
    facts = dossier.get("facts") if isinstance(dossier.get("facts"), dict) else {}
    display = facts.get("display") if isinstance(facts, dict) else {}
    if not isinstance(display, dict):
        return []
    return [str(value) for value in display.values() if value is not None]


def _shown_in_display(token: str, display_texts: list[str]) -> bool:
    for text in display_texts:
        if token == text or token in text:
            return True
    return False


def strip_duplicate_lines(text: str) -> str:
    """Keep the first copy of each non-empty line."""
    seen: set[str] = set()
    kept: list[str] = []
    for line in (text or "").splitlines():
        key = line.strip()
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        kept.append(line)
    return "\n".join(kept)


def _duplicate_lines(text: str) -> bool:
    seen: set[str] = set()
    for line in (text or "").splitlines():
        key = line.strip()
        if not key:
            continue
        if key in seen:
            return True
        seen.add(key)
    return False


def _rug_flags(dossier: dict[str, Any], reasons: list[str]) -> set[str]:
    facts = dossier.get("facts") if isinstance(dossier.get("facts"), dict) else {}
    rug = facts.get("rugcheck") if isinstance(facts, dict) and isinstance(facts.get("rugcheck"), dict) else {}
    blob = " ".join(reasons).lower()
    flags: set[str] = set()
    if (isinstance(rug, dict) and rug.get("rugged") is True) or "rugged" in blob:
        flags.add("rugged")
    danger = rug.get("danger_risks") if isinstance(rug, dict) else None
    if danger or "danger" in blob:
        flags.add("danger")
    insider = isinstance(rug, dict) and rug.get("cluster_status") == "insiders_flagged"
    if insider or "insider" in blob:
        flags.add("insider")
    return flags


def _supply_not_reported(dossier: dict[str, Any]) -> bool:
    facts = dossier.get("facts") if isinstance(dossier.get("facts"), dict) else {}
    display = facts.get("display") if isinstance(facts, dict) and isinstance(facts.get("display"), dict) else {}
    cg = facts.get("coingecko") if isinstance(facts, dict) and isinstance(facts.get("coingecko"), dict) else {}
    if isinstance(display, dict) and display.get("supply_coingecko") == "not reported":
        return True
    return isinstance(cg, dict) and cg.get("supply_ui") in (None, "")


def _has_prose(text: str) -> bool:
    """At least two sentences that contain real words, not bare numbers."""
    sentences = [part for part in re.split(r"[.!?]+", text or "") if re.search(r"[A-Za-z]{2,}", part or "")]
    words = re.findall(r"[A-Za-z]{2,}", text or "")
    return len(sentences) >= 2 and len(words) >= 8


def _has_display_figure(dossier: dict[str, Any]) -> bool:
    facts = dossier.get("facts") if isinstance(dossier.get("facts"), dict) else {}
    display = facts.get("display") if isinstance(facts, dict) else {}
    if not isinstance(display, dict):
        return False
    return any(NUMBER_RE.search(str(value or "")) for value in display.values())


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", (text or "").lower())


def echoes_prompt(summary: str, prompt: str, *, n: int = 6) -> bool:
    """True when a sentence copies the instruction, not the figures or reasons.

    `prompt` must be the instruction sentences only. Restating a figure is expected.
    """
    prompt_words = _words(prompt)
    if len(prompt_words) < n:
        return False
    prompt_grams = {tuple(prompt_words[i : i + n]) for i in range(len(prompt_words) - n + 1)}
    for sentence in re.split(r"[.\n]", summary or ""):
        words = _words(sentence)
        if len(words) < n:
            continue
        grams = [tuple(words[i : i + n]) for i in range(len(words) - n + 1)]
        if not grams:
            continue
        overlap = sum(1 for gram in grams if gram in prompt_grams)
        if overlap / len(grams) >= 0.5:
            return True
    return False


_CONDITIONAL_RE = re.compile(r"(?i)\b(?:if|would|until|once|when)\b")
_CHANGE_CONDITION_RE = re.compile(r"(?i)and the on-chain\b.+\bagree")
_COMPACT_VALUE_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9])(\d+(?:,\d{3})*(?:\.\d+)?)([kmbt])?(?![A-Za-z0-9])"
)
_COMPACT_MULT = {
    "k": Decimal("1000"),
    "m": Decimal("1000000"),
    "b": Decimal("1000000000"),
    "t": Decimal("1000000000000"),
}


def _skip_agreement_sentence(sentence: str) -> bool:
    """Change conditions are not claims about the current comparison."""
    if _CHANGE_CONDITION_RE.search(sentence or ""):
        return True
    if _CONDITIONAL_RE.search(sentence or "") and (
        _AGREE_RE.search(sentence or "") or _DIFFER_RE.search(sentence or "")
    ):
        return True
    return False


def _comparison_claims(text: str, dossier: dict[str, Any]) -> list[str]:
    """Agreement language in the prose must match the report's comparison rows."""
    if CHANGE_HEADING in (text or ""):
        prose = text.split(CHANGE_HEADING, 1)[0]
    else:
        prose = text or ""
    rows = dossier.get("disagreements") if isinstance(dossier.get("disagreements"), list) else []
    problems = []
    for sentence in re.split(r"[.\n]", prose):
        if _skip_agreement_sentence(sentence):
            continue
        low = sentence.lower()
        for row in rows:
            if not isinstance(row, dict) or row.get("status") not in {"agree", "differ"}:
                continue
            field = str(row.get("field") or "")
            names = [field.replace("_", " "), field, *_FIELD_ALIASES.get(field, ())]
            if not any(name and name.lower() in low for name in names):
                continue
            if row["status"] == "differ" and _AGREE_RE.search(sentence):
                problems.append(f"claims agreement on {field}")
            elif row["status"] == "agree" and _DIFFER_RE.search(sentence):
                problems.append(f"claims a difference on {field}")
    return problems


def validate_memo(
    text: str,
    dossier: dict[str, Any],
    *,
    reason_ids: list[str] | None = None,
    also: list[Any] | None = None,
    reasons: list[str] | None = None,
    prompt: str | None = None,
    require_shape: bool = True,
    require_prose: bool = False,
) -> dict[str, Any]:
    """Return ok plus the list of problems. Does not rewrite the memo."""
    problems: list[str] = []
    if not (text or "").strip():
        problems.append("memo is empty")
    flags = _rug_flags(dossier, list(reasons or []))
    if flags and RUGGED_DENIAL_RE.search(text or ""):
        problems.append("contradicts a reason: claims no ruggedness")
    if "insider" in flags and INSIDER_DENIAL_RE.search(text or ""):
        problems.append("contradicts a reason: claims no insider flag")
    if "danger" in flags and DANGER_DENIAL_RE.search(text or ""):
        problems.append("contradicts a reason: claims no danger flag")
    if _has_display_figure(dossier) and not _number_tokens(_strip_time_windows(text or "")):
        problems.append("memo contains no figures")
    if _duplicate_lines(text or ""):
        problems.append("duplicate lines")
    if require_shape and CHANGE_HEADING not in (text or ""):
        problems.append("missing heading: What would change this verdict")
    if require_prose and not _has_prose(text or ""):
        problems.append("summary is not prose")
    if re.search(r"(?i)previous summary rejected", text or ""):
        problems.append("echoes retry feedback")
    if _supply_not_reported(dossier) and re.search(
        r"(?i)supply.{0,80}(differ|mismatch|disagree|does not match|do not match)",
        text or "",
    ):
        problems.append("claims a supply mismatch")
    normalized = normalize_field_names(text or "")
    if NULL_DISPLAY_RE.search(normalized) or SNAKE_RE.search(normalized):
        problems.append("internal field name")
    if prompt and echoes_prompt(text or "", prompt):
        problems.append("echoes the prompt")
    problems.extend(_comparison_claims(text or "", dossier))
    forbidden = sorted({match.group(0).lower() for match in FORBIDDEN_RE.finditer(_mask_identity(text or "", dossier))})
    if forbidden:
        problems.append("trade wording: " + ", ".join(forbidden))
    allowed = collect_decimals(dossier)
    for item in also or []:
        allowed |= collect_decimals(item)
    invented = []
    display_texts = _display_texts(dossier)
    for match in _COMPACT_VALUE_RE.finditer(_strip_time_windows(normalized)):
        token = match.group(1)
        suffix = (match.group(2) or "").lower()
        written = token + (match.group(2) or "")
        if _shown_in_display(token, display_texts) or _shown_in_display(written, display_texts):
            continue
        try:
            number = Decimal(token.replace(",", ""))
        except InvalidOperation:
            continue
        if suffix:
            expanded = number * _COMPACT_MULT[suffix]
            quant = Decimal(1).scaleb(_COMPACT_MULT[suffix].adjusted() - _scale(token))
            if _matches_quant(expanded, quant, allowed):
                continue
        elif _matches(number, _scale(token), allowed):
            continue
        invented.append(written)
    if invented:
        problems.append("numbers not in the dossier: " + ", ".join(invented))
    display_texts = _display_texts(dossier)
    long_floats = [
        token.replace(",", "")
        for token in _number_tokens(_strip_time_windows(text or ""))
        if "." in token
        and significant_digits(token) > 8
        and not _shown_in_display(token.replace(",", ""), display_texts)
    ]
    if long_floats:
        problems.append("raw float with more than 8 significant digits: " + ", ".join(long_floats))
    if INSTRUCTION_RE.search(text or ""):
        problems.append("echoed instruction text")
    if require_shape:
        for rid in reason_ids or []:
            if not re.search(rf"(?i)(?<![A-Za-z0-9]){re.escape(rid)}(?![A-Za-z0-9])", text or ""):
                problems.append(f"missing reason id: {rid}")
    return {"ok": not problems, "problems": problems}
