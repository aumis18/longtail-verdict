"""Daily markdown brief and a static HTML page. No external assets."""

from __future__ import annotations

import html
from typing import Any

from longtail_verdict.config import ATTRIBUTION
from longtail_verdict.disagreement import differs
from longtail_verdict.memo import display_figures, format_supply_row, format_usd
from longtail_verdict.redact import hidden_label, is_offensive, mask_profanity, public_name, strip_format_controls

CSS = """
:root {
  --paper: #f3efe4;
  --ink: #1d1a16;
  --muted: #5e574c;
  --line: #d9d0c1;
  --card: #fffdf8;
  --ready: #1f6b45;
  --ready-bg: #e5f2ea;
  --block: #8d2f2a;
  --block-bg: #f8e8e4;
  --differ: #8a5a12;
  --differ-bg: #f8efd8;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--paper);
  color: var(--ink);
  font: 17px/1.5 Georgia, "Iowan Old Style", "Palatino Linotype", Palatino, serif;
}
main { max-width: 880px; margin: 0 auto; padding: 32px 20px 64px; }
header.page { border-bottom: 1px solid var(--ink); padding-bottom: 16px; margin-bottom: 24px; }
.kicker {
  font-family: ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace;
  font-size: 12px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--muted);
  margin: 0 0 8px;
}
h1 { font-size: 40px; line-height: 1.05; font-weight: 600; margin: 0 0 8px; }
h2 { font-size: 26px; margin: 0 0 8px; }
h3 { font-size: 16px; margin: 18px 0 6px; letter-spacing: 0.04em; text-transform: uppercase; }
.lede { font-size: 18px; margin: 0; }
.meta, .note, footer, td, th { font-family: ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace; font-size: 13px; }
.meta, .hash, .memo { overflow-wrap: anywhere; }
.meta { color: var(--muted); }
.counts { display: flex; gap: 12px; flex-wrap: wrap; margin: 18px 0; }
.stamp {
  display: inline-block;
  padding: 4px 8px;
  border: 1px solid currentColor;
  font-family: ui-monospace, Menlo, Consolas, monospace;
  font-size: 13px;
  letter-spacing: 0.06em;
}
.stamp.ready { color: var(--ready); background: var(--ready-bg); }
.stamp.block { color: var(--block); background: var(--block-bg); }
article.case {
  background: var(--card);
  border: 1px solid var(--line);
  padding: 18px 18px 8px;
  margin: 0 0 16px;
}
ul { margin: 6px 0 12px; padding-left: 18px; }
.table-scroll { overflow-x: auto; max-width: 100%; margin: 8px 0 14px; }
table { width: max-content; min-width: 100%; border-collapse: collapse; }
th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); vertical-align: top; white-space: nowrap; }
tr.differ td { background: var(--differ-bg); color: var(--differ); }
.memo { font-size: 17px; }
.hash { word-break: break-all; color: var(--muted); }
.caveat, .banner {
  border-left: 3px solid var(--ink);
  padding: 8px 12px;
  margin: 16px 0;
}
footer { margin-top: 28px; color: var(--muted); }
a { color: inherit; }
@media (max-width: 640px) {
  h1 { font-size: 32px; }
  main { padding: 20px 14px 48px; }
  article.case { padding: 14px 12px 4px; }
}
"""


def _attribution_html() -> str:
    return 'Data by CoinGecko — <a href="https://www.coingecko.com/">https://www.coingecko.com/</a>'


def _esc(value: Any) -> str:
    if value is None:
        return "unknown"
    return html.escape(str(value))


def _verdict_class(verdict: str) -> str:
    return "ready" if verdict == "READY_FOR_REVIEW" else "block"


def render_daily_markdown(report: dict[str, Any]) -> str:
    cases = report["cases"]
    ready = sum(1 for case in cases if case["verdict"] == "READY_FOR_REVIEW")
    blocked = len(cases) - ready
    lines = [
        f"# Long Tail Verdict — {report['generated_at']}",
        "",
        "Read-only research brief for brand-new Solana pools. "
        "The only verdicts are READY_FOR_REVIEW and BLOCK.",
        "",
        f"Mode: `{report['mode']}`. CoinGecko access: `{report['coingecko_mode']}`. "
        f"Candidates seen: {report.get('candidates_seen', len(cases))}. "
        f"Candidates checked: {report.get('candidates_checked', len(cases))}. "
        f"Limit: {report['limit']}.",
        "",
        f"READY_FOR_REVIEW: {ready}. BLOCK: {blocked}.",
        "",
        "READY_FOR_REVIEW means the checklist passed. It is not a statement that a pool is safe, "
        "and it is not a trade instruction.",
        "",
        ATTRIBUTION,
        "",
    ]
    if not cases:
        lines.append("No pools were returned.")
        lines.append("")
    duplicates = duplicate_symbols(cases)
    shared_mints = repeated_mints(cases)
    safe_names = report.get("safe_names", True)
    for case in cases:
        facts = case["dossier"]["facts"]
        lines.extend(
            _case_markdown(case, facts, duplicates, shared_mints=shared_mints, safe_names=safe_names)
        )
    lines.extend(
        [
            "## How to read a disagreement",
            "",
            "A row is a disagreement only when CoinGecko and the chain both had a value and those values did not match. "
            "A blank side is incomplete, which is unknown, not a match and not a filled-in number.",
            "",
            "## Limitations",
            "",
            "Holder share includes pool vaults when this desk cannot name them. "
            "Token-2022 extensions are not interpreted, so those mints are blocked. "
            "A missing required fact is blocked rather than guessed.",
            "",
            ATTRIBUTION,
            "",
        ]
    )
    return "\n".join(lines)


def holder_source_label(source: Any) -> str:
    labels = {
        "rugcheck_fallback": "rugcheck (holder fallback)",
        "coingecko_top_holders": "CoinGecko top holders",
        "solana_rpc": "Solana RPC",
        "unknown": "unknown",
        None: "unknown",
    }
    return labels.get(source, str(source or "unknown"))


def plain_reason_text(text: Any) -> str:
    """Reader-facing reason. Raw ids stay in the JSON."""
    shown = str(text or "")
    for raw, label in (
        ("coingecko_top_holders", "CoinGecko top holders"),
        ("rugcheck_fallback", "rugcheck (holder fallback)"),
        ("solana_rpc", "Solana RPC"),
        ("supply_ui", "supply"),
        ("top10_holder_pct", "top ten share"),
        ("top_holder_pct", "top holder share"),
        ("mint_authority", "mint authority"),
        ("freeze_authority", "freeze authority"),
    ):
        shown = shown.replace(raw, label)
    return shown


def _reason_bullet(note: dict[str, Any]) -> str:
    text = mask_profanity(plain_reason_text(note.get("text")))
    rid = str(note.get("id") or "")
    if rid in {"", "reason"}:
        return text
    return f"`{rid}` {text}"


def _status_label(row: dict[str, Any]) -> str:
    status = str(row.get("status") or "")
    if row.get("field") == "supply_ui" and row.get("comparison") == "relative" and row.get("tolerance"):
        if status in {"agree", "differ"}:
            return f"{status} (relative tolerance {row['tolerance']})"
    return status


def duplicate_symbols(cases: list[dict[str, Any]]) -> set[str]:
    counts: dict[str, int] = {}
    for case in cases:
        symbol = str(((case.get("dossier") or {}).get("facts") or {}).get("symbol") or "")
        if not symbol:
            continue
        key = symbol.casefold()
        counts[key] = counts.get(key, 0) + 1
    return {key for key, count in counts.items() if count > 1}


def repeated_mints(cases: list[dict[str, Any]]) -> set[str]:
    counts: dict[str, int] = {}
    for case in cases:
        mint = str(((case.get("dossier") or {}).get("facts") or {}).get("mint") or "")
        if not mint:
            continue
        counts[mint] = counts.get(mint, 0) + 1
    return {mint for mint, count in counts.items() if count > 1}


def symbol_label(
    symbol: Any,
    mint: Any,
    duplicates: set[str],
    *,
    pool: Any = None,
    repeated_mints: set[str] | None = None,
    safe_names: bool = True,
) -> str:
    """SMOKEY (8A8P…) when the symbol is shared. The same mint adds the pool too."""
    text = strip_format_controls(symbol or "")
    if text.startswith("[name hidden]"):
        return text if "(" in text else hidden_label(mint)
    if safe_names and text and is_offensive(text):
        return hidden_label(mint)
    if not text:
        return str(mint or "unknown")
    shown = mask_profanity(text)
    if text.casefold() in duplicates and mint:
        label = f"{shown} ({str(mint)[:4]}…"
        if repeated_mints and str(mint) in repeated_mints and pool:
            return f"{label} / pool {str(pool)[:4]}…)"
        return label + ")"
    return shown


def _pair(row: dict[str, Any]) -> tuple[str, str]:
    left = row.get("coingecko")
    right = row.get("onchain")
    if row.get("field") == "supply_ui":
        shown_left, shown_right = format_supply_row(left, right)
        if left in (None, "", "unknown"):
            shown_left = "not reported"
        if right in (None, "", "unknown"):
            shown_right = "unknown"
        return shown_left, shown_right
    return (_cell(left), _cell(right))


def _cell(value: Any) -> str:
    if value in (None, ""):
        return "unknown"
    return display_figures(str(value))


def _shown_price(value: Any) -> str:
    if value in (None, ""):
        return "unknown"
    return format_usd(value) or "unknown"


def _listing_line(listing: dict[str, Any]) -> str:
    return (
        f"CoinGecko price {_shown_price(listing.get('coingecko_price_usd'))}, "
        f"DexScreener price {_shown_price(listing.get('dexscreener_price_usd'))}, "
        f"relative gap {listing.get('relative_gap') or 'unknown'}, "
        f"status {listing.get('status')}."
    )


def _case_markdown(
    case: dict[str, Any],
    facts: dict[str, Any],
    duplicates: set[str],
    *,
    shared_mints: set[str] | None = None,
    safe_names: bool = True,
) -> list[str]:
    symbol = symbol_label(
        facts.get("symbol"),
        facts.get("mint"),
        duplicates,
        pool=facts.get("pool_address"),
        repeated_mints=shared_mints,
        safe_names=safe_names,
    )
    name = strip_format_controls(facts.get("name") or "unknown")
    if not str(name).startswith("[name hidden]"):
        name = public_name(name, facts.get("mint"), safe_names=safe_names)
    lines = [
        f"## {symbol} — {case['verdict']}",
        "",
        f"- Name: {name}",
        f"- Pool: `{facts.get('pool_address')}`",
        f"- Mint: `{facts.get('mint')}`",
        f"- DEX: {facts.get('dex') or 'unknown'}",
        f"- Created: {facts.get('pool_created_at') or 'unknown'}",
        f"- Dossier: `{case['dossier'].get('content_sha256')}`",
        f"- Memo source: `{case['memo']['source']}`",
        f"- Grounding: `{'pass' if case['memo']['grounding']['ok'] else 'fail'}`",
        f"- Holder source: {holder_source_label((case['dossier']['facts'].get('onchain') or {}).get('holder_source'))}",
    ]
    if case["memo"].get("llm_error"):
        lines.append(f"- Memo error: `{case['memo']['llm_error']}`")
    problems = case["memo"].get("grounding_problems") or []
    if problems:
        lines.append("- Grounding problems: " + "; ".join(str(item) for item in problems))
    lines.extend(
        [
            "",
            mask_profanity(case["memo"]["text"]),
            "",
        ]
    )
    notes = case.get("reason_notes") or []
    if notes:
        lines.append("Reasons:")
        lines.append("")
        for note in notes:
            lines.append(f"- {_reason_bullet(note)}")
        lines.append("")
    elif case["reasons"]:
        lines.append("Reasons:")
        lines.append("")
        for reason in case["reasons"]:
            lines.append(f"- {mask_profanity(plain_reason_text(reason))}")
        lines.append("")
    if case["passed"]:
        lines.append("Checklist lines that passed:")
        lines.append("")
        for item in case["passed"]:
            lines.append(f"- {mask_profanity(plain_reason_text(item))}")
        lines.append("")
    if case["warnings"]:
        lines.append("Warnings:")
        lines.append("")
        for item in case["warnings"]:
            lines.append(f"- {mask_profanity(plain_reason_text(item))}")
        lines.append("")
    rows = case["dossier"].get("disagreements") or []
    conflict = differs(rows)
    lines.append("### CoinGecko compared with the chain")
    lines.append("")
    if conflict:
        lines.append("Disagreement: at least one compared field does not match.")
        lines.append("")
    else:
        lines.append("No compared CoinGecko and on-chain values differ. Incomplete fields stay unknown.")
        lines.append("")
    lines.append("| Field | Status | CoinGecko | Source | Value |")
    lines.append("| --- | --- | --- | --- | --- |")
    for row in rows:
        lines.append(
            f"| {plain_reason_text(row.get('field'))} | {_status_label(row)} | {_pair(row)[0]} | "
            f"{holder_source_label(row.get('right_source') or 'solana_rpc')} | {_pair(row)[1]} |"
        )
    lines.append("")
    listing = facts.get("listing_cross_check") or {}
    lines.append("### Listing cross-check")
    lines.append("")
    lines.append(_listing_line(listing))
    lines.append("")
    lines.append("Evidence:")
    lines.append("")
    for item in case["dossier"].get("evidence") or []:
        state = "ok" if item.get("ok") else f"not ok ({item.get('error') or 'unknown'})"
        lines.append(f"- `{item.get('id')}` {item.get('source')} {item.get('kind')}: {state}")
    lines.append("")
    return lines


def render_daily_html(report: dict[str, Any]) -> str:
    cases = report["cases"]
    ready = sum(1 for case in cases if case["verdict"] == "READY_FOR_REVIEW")
    blocked = len(cases) - ready
    body = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<link rel="icon" href="data:,">',
        "<title>Long Tail Verdict</title>",
        f"<style>{CSS}</style>",
        "</head>",
        "<body>",
        "<main>",
        '<header class="page">',
        '<p class="kicker">Long Tail Verdict · Solana · read only</p>',
        "<h1>Daily pool brief</h1>",
        '<p class="lede">A checklist over a frozen CoinGecko and on-chain dossier. '
        "The only verdicts are READY_FOR_REVIEW and BLOCK.</p>",
        f'<p class="meta">Generated {_esc(report["generated_at"])} · mode {_esc(report["mode"])} · '
        f'CoinGecko {_esc(report["coingecko_mode"])} · {len(cases)} pools, limit {_esc(report["limit"])}</p>',
        "</header>",
        '<div class="counts">',
        f'<span class="stamp ready">READY_FOR_REVIEW {ready}</span>',
        f'<span class="stamp block">BLOCK {blocked}</span>',
        "</div>",
        '<p class="banner">READY_FOR_REVIEW means the checklist passed. It is not a statement that a pool is safe, '
        "and it is not a trade instruction.</p>",
        f"<p>{_attribution_html()}</p>",
    ]
    if not cases:
        body.append("<p>No pools were returned.</p>")
    duplicates = duplicate_symbols(cases)
    shared_mints = repeated_mints(cases)
    safe_names = report.get("safe_names", True)
    for case in cases:
        body.append(_case_html(case, duplicates, shared_mints=shared_mints, safe_names=safe_names))
    body.extend(
        [
            "<h2>Disagreement and missing data</h2>",
            "<p>A disagreement is two present values that do not match. "
            "A missing value stays unknown. It is not filled in, and it does not count as a match.</p>",
            "<p>Holder share includes pool vaults when this desk cannot name them. "
            "Token-2022 extensions are not interpreted, so those mints are blocked.</p>",
            f"<footer>{_attribution_html()}</footer>",
            "</main>",
            "</body>",
            "</html>",
        ]
    )
    return "\n".join(body)


def _case_html(
    case: dict[str, Any],
    duplicates: set[str],
    *,
    shared_mints: set[str] | None = None,
    safe_names: bool = True,
) -> str:
    facts = case["dossier"]["facts"]
    rows = case["dossier"].get("disagreements") or []
    conflict = differs(rows)
    name = strip_format_controls(facts.get("name") or "")
    if not str(name).startswith("[name hidden]"):
        name = public_name(name, facts.get("mint"), safe_names=safe_names)
    parts = [
        '<article class="case">',
        f'<p class="stamp {_verdict_class(case["verdict"])}">{_esc(case["verdict"])}</p>',
        f"<h2>{_esc(symbol_label(facts.get('symbol'), facts.get('mint'), duplicates, pool=facts.get('pool_address'), repeated_mints=shared_mints, safe_names=safe_names))} "
        f"<span class=\"meta\">{_esc(name)}</span></h2>",
        "<p class=\"meta\">"
        f"Pool {_esc(facts.get('pool_address'))}<br>Mint {_esc(facts.get('mint'))}<br>"
        f"DEX {_esc(facts.get('dex'))} · created {_esc(facts.get('pool_created_at'))}</p>",
        f'<p class="memo">{_esc(mask_profanity(case["memo"]["text"]))}</p>',
        f'<p class="meta">Memo {_esc(case["memo"]["source"])} · grounding '
        f'{"pass" if case["memo"]["grounding"]["ok"] else "fail"}'
        f' · holder source {_esc(holder_source_label((facts.get("onchain") or {}).get("holder_source")))}</p>',
    ]
    if case["memo"].get("llm_error"):
        parts.append(f'<p class="note">Memo error: {_esc(case["memo"]["llm_error"])}</p>')
    problems = case["memo"].get("grounding_problems") or []
    if problems:
        parts.append("<p class=\"note\">Grounding problems: " + _esc("; ".join(str(item) for item in problems)) + "</p>")
    notes = case.get("reason_notes") or []
    if notes:
        parts.append("<h3>Reasons</h3><ul>")
        parts.extend(
            f"<li>{_esc(_reason_bullet(note))}</li>" for note in notes
        )
        parts.append("</ul>")
    elif case["reasons"]:
        parts.append("<h3>Reasons</h3><ul>")
        parts.extend(f"<li>{_esc(mask_profanity(plain_reason_text(reason)))}</li>" for reason in case["reasons"])
        parts.append("</ul>")
    if case["passed"]:
        parts.append("<h3>Checklist</h3><ul>")
        parts.extend(f"<li>{_esc(mask_profanity(plain_reason_text(item)))}</li>" for item in case["passed"])
        parts.append("</ul>")
    if case["warnings"]:
        parts.append("<h3>Warnings</h3><ul>")
        parts.extend(f"<li>{_esc(mask_profanity(plain_reason_text(item)))}</li>" for item in case["warnings"])
        parts.append("</ul>")
    parts.append("<h3>CoinGecko compared with the chain</h3>")
    if conflict:
        parts.append('<p class="note">Disagreement: at least one compared field does not match.</p>')
    else:
        parts.append('<p class="note">No compared CoinGecko and on-chain values differ.</p>')
    parts.append(
        '<div class="table-scroll"><table><thead><tr><th>Field</th><th>Status</th><th>CoinGecko</th>'
        "<th>Source</th><th>Value</th></tr></thead><tbody>"
    )
    for row in rows:
        klass = ' class="differ"' if row.get("status") == "differ" else ""
        parts.append(
            f"<tr{klass}><td>{_esc(plain_reason_text(row.get('field')))}</td><td>{_esc(_status_label(row))}</td>"
            f"<td>{_esc(_pair(row)[0])}</td><td>{_esc(holder_source_label(row.get('right_source') or 'solana_rpc'))}</td>"
            f"<td>{_esc(_pair(row)[1])}</td></tr>"
        )
    parts.append("</tbody></table></div>")
    listing = facts.get("listing_cross_check") or {}
    parts.append("<h3>Listing cross-check</h3>")
    parts.append(
        "<p class=\"meta\">"
        f"{_esc(_listing_line(listing))}</p>"
    )
    parts.append("<h3>Evidence</h3><ul>")
    for item in case["dossier"].get("evidence") or []:
        state = "ok" if item.get("ok") else f"not ok ({item.get('error') or 'unknown'})"
        parts.append(f"<li><code>{_esc(item.get('id'))}</code> {_esc(item.get('source'))} {_esc(item.get('kind'))}: {_esc(state)}</li>")
    parts.append("</ul>")
    parts.append(f'<p class="hash">sha256 {_esc(case["dossier"].get("content_sha256"))}</p>')
    parts.append("</article>")
    return "\n".join(parts)


def render_scoreboard_markdown(summary: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    lines = [
        f"# Hit / miss scoreboard — {summary['generated_at']}",
        "",
        summary["caveat"],
        "",
        f"Logged verdicts: {summary['rows']}. Not due yet: {summary['not_due']}. "
        f"Unique later readings: {summary['readings']}.",
        "",
        f"Scored readings: {summary['scored']}. Hits: {summary['hits']}. Misses: {summary['misses']}. "
        f"Unscored readings: {summary['unscored']}.",
        "",
        "A hit is a BLOCK whose price or reserve later collapsed, or a READY_FOR_REVIEW whose price and reserve both held. "
        "A miss is the opposite. Mixed moves and missing later quotes are not scored. "
        "Collapse means price or reserve fell to 20 percent or less of the logged value. "
        "Held means both stayed at 50 percent or more. "
        "One later quote can fill every horizon that is already due; those horizons share a reading and the headline counts that reading once.",
        "",
        "| Horizon | Hit | Miss | Unscored | Not filled |",
        "| --- | --- | --- | --- | --- |",
    ]
    for name, counts in summary["horizons"].items():
        lines.append(
            f"| {name} | {counts['hit']} | {counts['miss']} | {counts['unscored']} | {counts['empty']} |"
        )
    lines.extend(["", "## Verdicts", ""])
    for row in rows:
        lines.append(
            f"- {row.get('symbol') or row.get('pool_address')} {row.get('verdict')} at {row.get('at')} "
            f"price {row.get('price_usd')} reserve {row.get('reserve_usd')}"
        )
        rechecks = row.get("rechecks") or {}
        if not rechecks:
            lines.append("  - no later reading")
        for name, check in rechecks.items():
            lines.append(
                f"  - {name}: outcome {check.get('outcome')}, score {check.get('score')}, "
                f"later price {check.get('price_usd') or 'unknown'}, later reserve {check.get('reserve_usd') or 'unknown'}, "
                f"age hours {check.get('observed_age_hours')}"
            )
        lines.append("")
    lines.append(ATTRIBUTION)
    lines.append("")
    return "\n".join(lines)


def render_scoreboard_html(summary: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    horizon_rows = []
    for name, counts in summary["horizons"].items():
        horizon_rows.append(
            "<tr>"
            f"<td>{_esc(name)}</td><td>{counts['hit']}</td><td>{counts['miss']}</td>"
            f"<td>{counts['unscored']}</td><td>{counts['empty']}</td></tr>"
        )
    body_rows = []
    for row in rows:
        lines = [
            f"<li><strong>{_esc(row.get('symbol') or row.get('pool_address'))}</strong> "
            f'<span class="stamp {_verdict_class(str(row.get("verdict")))}">{_esc(row.get("verdict"))}</span> '
            f"logged {_esc(row.get('at'))}, price {_esc(row.get('price_usd'))}, reserve {_esc(row.get('reserve_usd'))}<ul>"
        ]
        rechecks = row.get("rechecks") or {}
        if not rechecks:
            lines.append("<li>no later reading</li>")
        for name, check in rechecks.items():
            lines.append(
                f"<li>{_esc(name)}: {_esc(check.get('outcome'))} / {_esc(check.get('score'))}, "
                f"price {_esc(check.get('price_usd'))}, reserve {_esc(check.get('reserve_usd'))}, "
                f"age hours {_esc(check.get('observed_age_hours'))}</li>"
            )
        lines.append("</ul></li>")
        body_rows.append("\n".join(lines))
    return "\n".join(
        [
            "<!DOCTYPE html>",
            '<html lang="en"><head><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            '<link rel="icon" href="data:,">',
            "<title>Long Tail scoreboard</title>",
            f"<style>{CSS}</style></head><body><main>",
            '<p class="kicker">Long Tail Verdict · scoreboard</p>',
            "<h1>Hit / miss, after the fact</h1>",
            f'<p class="caveat">{_esc(summary["caveat"])}</p>',
            f"<p>Logged verdicts {_esc(summary['rows'])}. Not due {_esc(summary['not_due'])}. "
            f"Unique later readings {_esc(summary['readings'])}. "
            f"Scored {_esc(summary['scored'])}. Hits {_esc(summary['hits'])}. "
            f"Misses {_esc(summary['misses'])}. Unscored {_esc(summary['unscored'])}.</p>",
            "<p>A hit is a BLOCK whose price or reserve later collapsed, or a READY_FOR_REVIEW whose price and reserve both held. "
            "A miss is the opposite. Collapse means price or reserve fell to 20 percent or less of the logged value. "
            "Held means both stayed at 50 percent or more. "
            "One later quote can fill every horizon that is already due; the headline counts that reading once.</p>",
            '<div class="table-scroll"><table><thead><tr><th>Horizon</th><th>Hit</th><th>Miss</th><th>Unscored</th><th>Not filled</th></tr></thead><tbody>',
            *horizon_rows,
            "</tbody></table></div>",
            "<ul>",
            *body_rows,
            "</ul>",
            f"<footer>{_attribution_html()}</footer>",
            "</main></body></html>",
        ]
    )
