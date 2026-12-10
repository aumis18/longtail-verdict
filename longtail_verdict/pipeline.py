"""Build a frozen dossier, judge it, then write a grounded memo."""

from __future__ import annotations

import hashlib
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from typing import Any, Optional

from paperdesk.dossier import stamp
from paperdesk.judge import BLOCK, READY, decide
from paperdesk.risk import (
    holders_from_rugcheck,
    normalize_authority,
    parse_largest_accounts,
    parse_mint_account,
    parse_rugcheck,
)
from paperdesk.scout import ScoutHit, hits_from_dexscreener, hits_from_geckoterminal

from longtail_verdict.config import ATTRIBUTION, Gates
from longtail_verdict.disagreement import compare, differs, listing_cross_check
from longtail_verdict.grounding import strip_duplicate_lines, validate_memo
from longtail_verdict.redact import hidden_label, is_offensive, public_name, scrub_tree, strip_format_controls
from longtail_verdict.llm import MemoClient
from longtail_verdict.memo import (
    SUMMARY_SYSTEM,
    attach_display,
    compose_memo,
    display_figures,
    format_supply_row,
    format_usd,
    reason_notes,
    retry_prompt,
    polish_summary,
    summary_prompt,
    template_memo,
)


def _reported_supply(value: Any) -> Optional[str]:
    """CoinGecko sends 0.0 and null for a supply it does not know. That is unknown."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if text.lower() in {"", "null", "none", "unknown"}:
        return None
    try:
        if Decimal(text) == 0:
            return None
    except (InvalidOperation, ValueError):
        return None
    return text


def _attrs(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict) or payload.get("unavailable"):
        return {}
    data = payload.get("data")
    if isinstance(data, dict):
        attrs = data.get("attributes")
        if isinstance(attrs, dict):
            return attrs
    return {}


def _text(value: Any) -> Optional[str]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    if isinstance(value, int):
        return str(value)
    return None


def _first(*values: Any) -> Optional[str]:
    for value in values:
        text = _text(value)
        if text is not None:
            return text
    return None


def _cg_authority(info_attrs: dict[str, Any], key: str) -> str:
    if key not in info_attrs:
        return "unknown"
    return normalize_authority(info_attrs.get(key))


def holders_from_coingecko(payload: Any) -> dict[str, Any]:
    """Holder share from CoinGecko top_holders. Third source, after RPC and rugcheck."""
    empty = {
        "ok": False,
        "error": "coingecko_holders_unavailable",
        "top_holder_pct": None,
        "top10_holder_pct": None,
        "holder_count_returned": 0,
    }
    if not isinstance(payload, dict) or payload.get("unavailable"):
        return empty
    holders = None
    data = payload.get("data")
    if isinstance(data, dict):
        attrs = data.get("attributes") or {}
        if isinstance(attrs, dict):
            holders = attrs.get("holders") or attrs.get("top_holders")
    if not isinstance(holders, list):
        holders = payload.get("holders") if isinstance(payload.get("holders"), list) else None
    if not isinstance(holders, list):
        return empty
    pcts: list[Decimal] = []
    for row in holders:
        if not isinstance(row, dict):
            continue
        raw = next((row.get(key) for key in ("percentage", "pct", "percent") if row.get(key) is not None), None)
        if raw is None:
            continue
        try:
            pcts.append(Decimal(str(raw)))
        except (InvalidOperation, ValueError):
            continue
    if not pcts:
        return empty
    pcts.sort(reverse=True)
    top10 = sum(pcts[:10], Decimal(0))
    return {
        "ok": True,
        "error": None,
        "top_holder_pct": format(pcts[0].quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN), "f"),
        "top10_holder_pct": format(top10.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN), "f"),
        "holder_count_returned": len(pcts),
    }


def _top_holder_pct(payload: Any) -> Optional[str]:
    if not isinstance(payload, dict) or payload.get("unavailable"):
        return None
    holders = None
    data = payload.get("data")
    if isinstance(data, dict):
        attrs = data.get("attributes") or {}
        if isinstance(attrs, dict):
            holders = attrs.get("holders") or attrs.get("top_holders")
    if not isinstance(holders, list) or not holders:
        holders = payload.get("holders") if isinstance(payload.get("holders"), list) else None
    if not isinstance(holders, list) or not holders or not isinstance(holders[0], dict):
        return None
    first = holders[0]
    for key in ("percentage", "pct", "percent"):
        if first.get(key) is not None:
            return str(first[key])
    return None


def _evidence(eid: str, source: str, kind: str, *, ok: bool, payload: Any, error: Optional[str], now: str) -> dict[str, Any]:
    return {
        "id": eid,
        "source": source,
        "kind": kind,
        "retrieved_at": now,
        "ok": ok,
        "error": error,
        "payload": payload if payload is not None else {"missing": True},
    }


def _overlay(hit: ScoutHit, pool_payload: Any) -> tuple[ScoutHit, bool]:
    if not isinstance(pool_payload, dict) or pool_payload.get("unavailable"):
        return hit, False
    refreshed = hits_from_geckoterminal(pool_payload)
    if not refreshed:
        return hit, False
    match = next((item for item in refreshed if item.pool_address == hit.pool_address), refreshed[0])
    return (
        ScoutHit(
            pool_address=hit.pool_address,
            mint=hit.mint,
            quote_mint=match.quote_mint or hit.quote_mint,
            name=hit.name or (match.name if match.mint == hit.mint else None),
            symbol=hit.symbol or (match.symbol if match.mint == hit.mint else None),
            quote_symbol=hit.quote_symbol or match.quote_symbol,
            dex=match.dex or hit.dex,
            pool_created_at=match.pool_created_at or hit.pool_created_at,
            price_usd=hit.price_usd or (match.price_usd if match.mint == hit.mint else None),
            reserve_usd=match.reserve_usd or hit.reserve_usd,
            volume_usd_h24=match.volume_usd_h24 or hit.volume_usd_h24,
            fdv_usd=hit.fdv_usd or (match.fdv_usd if match.mint == hit.mint else None),
            source=hit.source,
        ),
        True,
    )


def research_hit(
    hit: ScoutHit,
    extra: dict[str, Any],
    *,
    now: str,
    gates: Gates,
    data_mode: str,
    safe_names: bool = True,
) -> dict[str, Any]:
    token_attrs = _attrs(extra.get("token"))
    info_attrs = _attrs(extra.get("info"))
    hit, pool_ok = _overlay(hit, extra.get("pool"))
    dex_hits = []
    dex_payload = extra.get("dexscreener")
    if isinstance(dex_payload, dict) and not dex_payload.get("unavailable"):
        parsed = hits_from_dexscreener(dex_payload)
        dex_hits = [item for item in parsed if item.mint == hit.mint and item.pool_address == hit.pool_address]
        if not dex_hits:
            dex_hits = [item for item in parsed if item.mint == hit.mint]
    dex_hit = dex_hits[0] if dex_hits else None
    mint_parsed = parse_mint_account(extra.get("rpc_mint"))
    holders_parsed = parse_largest_accounts(
        extra.get("rpc_holders"),
        supply_raw=mint_parsed.get("supply_raw"),
        decimals=mint_parsed.get("decimals"),
    )
    rug = parse_rugcheck(extra.get("rugcheck"))
    rug_holders = holders_from_rugcheck(extra.get("rugcheck"))
    cg_holders = holders_from_coingecko(extra.get("top_holders"))
    holder_source = "unknown"
    top_holder_pct = holders_parsed.get("top_holder_pct")
    top10_holder_pct = holders_parsed.get("top10_holder_pct")
    holder_count = holders_parsed.get("holder_count_returned")
    holder_error = None if holders_parsed.get("ok") else holders_parsed.get("error")
    if holders_parsed.get("ok"):
        holder_source = "solana_rpc"
    elif rug_holders.get("ok"):
        holder_source = "rugcheck_fallback"
        top_holder_pct = rug_holders.get("top_holder_pct")
        top10_holder_pct = rug_holders.get("top10_holder_pct")
        holder_count = rug_holders.get("holder_count_returned")
    elif cg_holders.get("ok"):
        holder_source = "coingecko_top_holders"
        top_holder_pct = cg_holders.get("top_holder_pct")
        top10_holder_pct = cg_holders.get("top10_holder_pct")
        holder_count = cg_holders.get("holder_count_returned")
    rug["holder_source"] = holder_source
    if holder_source == "rugcheck_fallback":
        rug["top_holder_pct"] = top_holder_pct
        rug["top10_holder_pct"] = top10_holder_pct
    symbol = strip_format_controls(_first(info_attrs.get("symbol"), token_attrs.get("symbol"), hit.symbol)) or None
    name = strip_format_controls(_first(info_attrs.get("name"), token_attrs.get("name"), hit.name)) or None
    cg_price = _first(hit.price_usd, token_attrs.get("price_usd"))
    cg_supply = _reported_supply(token_attrs.get("normalized_total_supply"))
    cg_decimals = token_attrs.get("decimals")
    if cg_decimals is None:
        cg_decimals = info_attrs.get("decimals")
    if isinstance(cg_decimals, str) and cg_decimals.isdigit():
        cg_decimals = int(cg_decimals)
    if not isinstance(cg_decimals, int):
        cg_decimals = None
    holders_count = (info_attrs.get("holders") or {}).get("count") if isinstance(info_attrs.get("holders"), dict) else None
    if isinstance(holders_count, str) and holders_count.isdigit():
        holders_count = int(holders_count)
    if not isinstance(holders_count, int):
        holders_count = None
    gt_score = info_attrs.get("gt_score")
    facts = {
        "network": "solana",
        "pool_address": hit.pool_address,
        "mint": hit.mint,
        "symbol": symbol,
        "name": name,
        "dex": hit.dex,
        "quote_symbol": hit.quote_symbol,
        "pool_created_at": hit.pool_created_at,
        "data_mode": data_mode,
        "attribution": ATTRIBUTION,
        "coingecko": {
            "price_usd": cg_price,
            "reserve_usd": hit.reserve_usd,
            "volume_usd_h24": hit.volume_usd_h24,
            "fdv_usd": hit.fdv_usd,
            "decimals": cg_decimals,
            "supply_ui": cg_supply,
            "mint_authority": _cg_authority(info_attrs, "mint_authority"),
            "freeze_authority": _cg_authority(info_attrs, "freeze_authority"),
            "top_holder_pct": _top_holder_pct(extra.get("top_holders")),
            "holders_count": holders_count,
            "gt_score": None if gt_score is None else str(gt_score),
            "price_source": "pool" if pool_ok and hit.price_usd else ("discovery" if cg_price else None),
        },
        "onchain": {
            "account_found": mint_parsed.get("account_found"),
            "program": mint_parsed.get("program"),
            "initialized": mint_parsed.get("initialized"),
            "decimals": mint_parsed.get("decimals"),
            "supply_raw": mint_parsed.get("supply_raw"),
            "supply_ui": mint_parsed.get("supply_ui"),
            "mint_authority": mint_parsed.get("mint_authority"),
            "freeze_authority": mint_parsed.get("freeze_authority"),
            "mint_authority_pubkey": mint_parsed.get("mint_authority_pubkey"),
            "freeze_authority_pubkey": mint_parsed.get("freeze_authority_pubkey"),
            "top_holder_pct": top_holder_pct,
            "top10_holder_pct": top10_holder_pct,
            "holder_count_returned": holder_count,
            "holder_source": holder_source,
            "holder_error": holder_error,
            "error": mint_parsed.get("error"),
        },
        "rugcheck": {
            "ok": rug.get("ok"),
            "error": rug.get("error"),
            "rugged": rug.get("rugged"),
            "score_normalised": rug.get("score_normalised"),
            "mint_authority": rug.get("mint_authority"),
            "freeze_authority": rug.get("freeze_authority"),
            "danger_risks": rug.get("danger_risks"),
            "warning_risks": rug.get("warning_risks"),
            "insider_networks": rug.get("insider_networks"),
            "insider_holders": rug.get("insider_holders"),
            "cluster_status": rug.get("cluster_status"),
        },
        "gates": gates.as_dict(),
    }
    attach_display(facts)
    facts["listing_cross_check"] = listing_cross_check(
        facts["coingecko"]["price_usd"],
        dex_hit.price_usd if dex_hit else None,
        block_line=gates.listing_price_rel_block,
    )
    rows = compare(facts, gates.as_dict())
    for row in rows:
        if row.get("field") == "top_holder_pct" and holder_source != "solana_rpc":
            row["right_source"] = holder_source
        else:
            row["right_source"] = "solana_rpc"
    evidence = [
        _evidence("ev-cg-discovery", "coingecko", "new_pool", ok=True, payload=hit.as_dict(), error=None, now=now),
        _evidence(
            "ev-cg-pool",
            "coingecko",
            "pool",
            ok=pool_ok,
            payload=extra.get("pool") if extra.get("pool") is not None else {"missing": True},
            error=None if pool_ok else _error_of(extra.get("pool"), "pool_not_fetched"),
            now=now,
        ),
        _evidence(
            "ev-cg-token",
            "coingecko",
            "token",
            ok=bool(token_attrs),
            payload=extra.get("token") if extra.get("token") is not None else {"missing": True},
            error=None if token_attrs else _error_of(extra.get("token"), "token_not_fetched"),
            now=now,
        ),
        _evidence(
            "ev-cg-info",
            "coingecko",
            "token_info",
            ok=bool(info_attrs),
            payload=extra.get("info") if extra.get("info") is not None else {"missing": True},
            error=None if info_attrs else _error_of(extra.get("info"), "info_not_fetched"),
            now=now,
        ),
        _evidence(
            "ev-cg-holders",
            "coingecko",
            "top_holders",
            ok=facts["coingecko"]["top_holder_pct"] is not None,
            payload=extra.get("top_holders") if extra.get("top_holders") is not None else {"missing": True},
            error=None if facts["coingecko"]["top_holder_pct"] is not None else _error_of(extra.get("top_holders"), "holders_not_fetched"),
            now=now,
        ),
        _evidence(
            "ev-rpc-mint",
            "solana_rpc",
            "mint_account",
            ok=bool(mint_parsed.get("ok")),
            payload=mint_parsed,
            error=mint_parsed.get("error"),
            now=now,
        ),
        _evidence(
            "ev-rpc-holders",
            "solana_rpc",
            "largest_accounts",
            ok=bool(holders_parsed.get("ok")),
            payload=holders_parsed,
            error=holders_parsed.get("error"),
            now=now,
        ),
        _evidence(
            "ev-dex-pair",
            "dexscreener",
            "pair",
            ok=dex_hit is not None,
            payload=dex_hit.as_dict() if dex_hit else (dex_payload or {"missing": True}),
            error=None if dex_hit else _error_of(dex_payload, "dexscreener_not_fetched"),
            now=now,
        ),
        _evidence(
            "ev-rugcheck",
            "rugcheck",
            "report",
            ok=bool(rug.get("ok")),
            payload=rug,
            error=rug.get("error"),
            now=now,
        ),
    ]
    raw_identity = None
    shown_symbol = symbol
    shown_name = name
    if (symbol and is_offensive(symbol)) or (name and is_offensive(name)):
        raw_identity = {"mint": hit.mint, "name": name, "symbol": symbol}
        if safe_names:
            shown_symbol = hidden_label(hit.mint)
            shown_name = hidden_label(hit.mint)
        else:
            shown_symbol = public_name(symbol, hit.mint, safe_names=False)
            shown_name = public_name(name, hit.mint, safe_names=False)
        facts["symbol"] = shown_symbol
        facts["name"] = shown_name
        replacements = []
        if symbol and shown_symbol != symbol:
            replacements.append((str(symbol), shown_symbol))
        if name and shown_name != name:
            replacements.append((str(name), shown_name))
        if replacements:
            evidence = scrub_tree(evidence, replacements)
    dossier = stamp(
        {
            "schema": "longtail-verdict.dossier.v1",
            "frozen_at": now,
            "subject": {
                "network": "solana",
                "pool_address": hit.pool_address,
                "mint": hit.mint,
                "symbol": shown_symbol,
                "name": shown_name,
            },
            "facts": facts,
            "disagreements": rows,
            "evidence": evidence,
        }
    )
    decision = decide(dossier)
    reasons = list(decision["reasons"])
    for row in differs(rows):
        if row.get("coingecko") in (None, "", "unknown") or row.get("onchain") in (None, "", "unknown"):
            continue
        if row.get("field") == "supply_ui":
            left, right = format_supply_row(row.get("coingecko"), row.get("onchain"))
            reasons.append(f"CoinGecko supply {left} differs from on-chain supply {right}")
            continue
        reasons.append(
            f"CoinGecko {row['field']} {display_figures(str(row.get('coingecko')))} "
            f"differs from on-chain {row['field']} {display_figures(str(row.get('onchain')))}"
        )
    listing = facts["listing_cross_check"]
    if listing.get("status") == "differ":
        reasons.append(listing_reason(listing))
    for field in ("mint_authority", "freeze_authority"):
        left = rug.get(field)
        right = mint_parsed.get(field)
        if left in {"revoked", "active"} and right in {"revoked", "active"} and left != right:
            reasons.append(f"rugcheck {field} {left} differs from on-chain {field} {right}")
    if holder_source in {"rugcheck_fallback", "coingecko_top_holders"}:
        reasons = [_relabel_holder_reason(reason, holder_source) for reason in reasons]
    if extra.get("_timed_out"):
        reasons.append("pool reads timed out")
    verdict = BLOCK if reasons else READY
    if verdict == READY:
        passed = list(decision["passed"])
        if holder_source in {"rugcheck_fallback", "coingecko_top_holders"}:
            passed = [_relabel_holder_reason(item, holder_source) for item in passed]
    else:
        passed = []
    warnings = list(decision["warnings"])
    if holder_source in {"rugcheck_fallback", "coingecko_top_holders"}:
        warnings.append(f"holder_source={holder_source}")
    reasons = [display_figures(reason) for reason in reasons]
    passed = [display_figures(item) for item in passed]
    if verdict not in {READY, BLOCK}:
        raise RuntimeError("verdict escaped the allowed pair")
    return {
        "dossier": dossier,
        "verdict": verdict,
        "reasons": reasons,
        "warnings": warnings,
        "passed": passed,
        "hit": hit.as_dict(),
        "reason_notes": reason_notes(reasons, facts.get("gates") or {}),
        "raw_identity": raw_identity,
    }


def _relabel_holder_reason(text: str, source: str) -> str:
    return (
        text.replace("on-chain top ten holder", f"{source} top ten holder")
        .replace("on-chain top holder", f"{source} top holder")
    )


def _error_of(payload: Any, default: str) -> str:
    if isinstance(payload, dict):
        reason = payload.get("reason") or payload.get("error")
        if reason:
            return str(reason)
    if payload is None:
        return default
    return default


def listing_reason(listing: dict[str, Any]) -> str:
    """Price disagreement in display figures, not the raw 60-digit float."""
    cg = format_usd(listing.get("coingecko_price_usd")) or "unknown"
    dex = format_usd(listing.get("dexscreener_price_usd")) or "unknown"
    gap = listing.get("relative_gap") or "unknown"
    line = listing.get("block_line")
    return (
        f"CoinGecko price {cg} and DexScreener price {dex} "
        f"differ by relative gap {gap} which is above {line}"
    )


def _template_summary(case: dict[str, Any]) -> str:
    text = template_memo(
        case["dossier"],
        verdict=case["verdict"],
        reasons=case["reasons"],
        warnings=case["warnings"],
        notes=list(case.get("reason_notes") or []),
    )
    start = text.find("Sources:")
    end = text.find("\nReport reasons:")
    if start == -1 or end == -1 or end <= start:
        return text
    return text[start:end].split("\n\n", 1)[-1].strip()


def _summary_check(
    summary: str,
    dossier: dict[str, Any],
    notes: list[dict[str, str]],
    *,
    prompt: Optional[str] = None,
) -> dict[str, Any]:
    return validate_memo(
        summary,
        dossier,
        also=[note["text"] for note in notes] + [note["change"] for note in notes],
        reasons=[note["text"] for note in notes],
        prompt=prompt,
        require_shape=False,
        require_prose=True,
    )


def _publish(
    case: dict[str, Any],
    summary: str,
    *,
    source: str,
    check: dict[str, Any],
    error: Optional[str],
    cost: str,
    rejected: Optional[str] = None,
    problems: Optional[list[str]] = None,
) -> dict[str, Any]:
    text = compose_memo(
        case["dossier"],
        verdict=case["verdict"],
        notes=list(case.get("reason_notes") or []),
        warnings=case.get("warnings") or [],
        summary=strip_duplicate_lines(summary),
    )
    return {
        "text": text,
        "source": source,
        "grounding": check,
        "rejected_text": None if not rejected else rejected[:500],
        "grounding_problems": list(problems or []),
        "llm_error": error,
        "cost_usd": cost,
    }


def write_memo(case: dict[str, Any], *, client: Optional[MemoClient], use_llm: bool) -> dict[str, Any]:
    """Code writes the shell. The model writes only the short summary."""
    dossier = case["dossier"]
    notes = list(case.get("reason_notes") or [])
    template_summary = _template_summary(case)
    template_check = _summary_check(template_summary, dossier, notes)
    if not use_llm or client is None:
        return _publish(
            case,
            template_summary if template_check["ok"] else "Summary withheld.",
            source="template",
            check=template_check,
            error=None if template_check["ok"] else "grounding rejected: " + "; ".join(template_check["problems"]),
            cost="0",
            rejected=None if template_check["ok"] else template_summary,
            problems=[] if template_check["ok"] else list(template_check["problems"]),
        )
    user = summary_prompt(dossier, case["reasons"], notes)
    instruction = SUMMARY_SYSTEM
    purpose = f"memo:{case['hit'].get('mint')}"
    result = client.complete(
        system=SUMMARY_SYSTEM,
        user=user,
        fallback=template_summary,
        purpose=purpose,
    )
    if result.source != "xava":
        return _publish(
            case,
            template_summary,
            source=result.source,
            check=template_check,
            error=result.error,
            cost=result.cost_usd,
        )
    cleaned = polish_summary(result.text or "")
    check = _summary_check(cleaned, dossier, notes, prompt=instruction)
    if not check["ok"]:
        retry = client.complete(
            system=SUMMARY_SYSTEM,
            user=retry_prompt(
                dossier,
                verdict=case["verdict"],
                reasons=case["reasons"],
                problems=check["problems"],
                notes=notes,
            ),
            fallback=template_summary,
            purpose=purpose + ":retry",
        )
        if retry.source == "xava":
            check_retry = _summary_check(polish_summary(retry.text or ""), dossier, notes, prompt=instruction)
            if check_retry["ok"]:
                return _publish(
                    case,
                    polish_summary(retry.text or ""),
                    source="xava",
                    check=check_retry,
                    error=None,
                    cost=retry.cost_usd,
                )
            check = check_retry
            result = retry
        problems = list(check["problems"])
        return _publish(
            case,
            template_summary,
            source="template_grounding_rejected",
            check=template_check if template_check["ok"] else check,
            error=("grounding rejected: " + "; ".join(problems))[:300],
            cost=result.cost_usd,
            rejected=result.text,
            problems=problems,
        )
    return _publish(
        case,
        cleaned,
        source="xava",
        check=check,
        error=None,
        cost=result.cost_usd,
    )


def verdict_record(case: dict[str, Any], memo: dict[str, Any], *, now: str) -> dict[str, Any]:
    facts = case["dossier"]["facts"]
    identity = f"{facts.get('pool_address')}|{facts.get('mint')}|{now}|{case['verdict']}"
    return {
        "verdict_id": "v-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12],
        "at": now,
        "pool_address": facts.get("pool_address"),
        "mint": facts.get("mint"),
        "symbol": facts.get("symbol"),
        "name": facts.get("name"),
        "verdict": case["verdict"],
        "reasons": case["reasons"],
        "warnings": case["warnings"],
        "price_usd": (facts.get("coingecko") or {}).get("price_usd"),
        "reserve_usd": (facts.get("coingecko") or {}).get("reserve_usd"),
        "dossier_sha256": case["dossier"].get("content_sha256"),
        "memo_source": memo.get("source"),
        "memo_error": memo.get("llm_error"),
        "memo_grounding_problems": list(memo.get("grounding_problems") or []),
        "memo_rejected_text": (memo.get("rejected_text") or "")[:500],
        "grounding_ok": bool((memo.get("grounding") or {}).get("ok")),
        "rechecks": {},
    }
