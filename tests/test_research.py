"""Offline checks for the dossier, the judge, disagreements, and grounding."""

from __future__ import annotations

import base64

from paperdesk.dossier import verify
from paperdesk.judge import BLOCK, READY, decide
from paperdesk.risk import (
    TOKEN_2022_PROGRAM,
    TOKEN_PROGRAM,
    encode_mint_account,
    parse_largest_accounts,
    parse_mint_account,
)
from paperdesk.scout import hits_from_dexscreener, hits_from_geckoterminal

from longtail_verdict.config import Gates
from longtail_verdict.grounding import validate_memo
from longtail_verdict.pipeline import research_hit, write_memo
from longtail_verdict.sources import extra_from_bundle, hits_from_bundle, load_bundle

NOW = "2026-12-05T12:00:00Z"


def _cases():
    bundle = load_bundle()
    found = {}
    for hit in hits_from_bundle(bundle):
        case = research_hit(
            hit,
            extra_from_bundle(bundle, hit.mint),
            now=NOW,
            gates=Gates(),
            data_mode="fixtures",
        )
        memo = write_memo(case, client=None, use_llm=False)
        case["memo"] = memo
        found[hit.symbol] = case
    return found


def test_fixture_verdicts_and_hashes():
    cases = _cases()
    assert set(cases) == {"NORTH", "MINTY", "SPLIT"}
    assert cases["NORTH"]["verdict"] == READY
    assert cases["MINTY"]["verdict"] == BLOCK
    assert cases["SPLIT"]["verdict"] == BLOCK
    for case in cases.values():
        assert verify(case["dossier"])
        assert case["verdict"] in {READY, BLOCK}
        assert case["memo"]["grounding"]["ok"]
        assert case["memo"]["source"] == "template"
        assert "What would change this verdict" in case["memo"]["text"]


def test_supply_agree_shows_the_relative_tolerance():
    north = _cases()["NORTH"]
    row = next(item for item in north["dossier"]["disagreements"] if item["field"] == "supply_ui")
    assert row["status"] == "agree"
    assert row["comparison"] == "relative"
    assert row["tolerance"] == "0.01"
    from longtail_verdict.report import render_daily_markdown

    text = render_daily_markdown(
        {
            "generated_at": NOW,
            "mode": "fixtures",
            "coingecko_mode": "fixture",
            "limit": 10,
            "candidates_seen": 1,
            "candidates_checked": 1,
            "cases": [north],
        }
    )
    assert "agree (relative tolerance 0.01)" in text
    assert "| supply | agree (relative tolerance 0.01) | 1.00B | Solana RPC | 1.00B |" in text


def test_ready_case_has_no_disagreement():
    north = _cases()["NORTH"]
    statuses = {row["status"] for row in north["dossier"]["disagreements"]}
    assert "differ" not in statuses
    assert north["dossier"]["facts"]["listing_cross_check"]["status"] == "within_band"
    assert any("LP Unlocked" in item for item in north["warnings"])
    assert north["reasons"] == []


def test_block_reasons_are_specific_and_not_trades():
    minty = _cases()["MINTY"]
    text = " ".join(minty["reasons"]).lower()
    assert "mint authority is active" in text
    assert "932.54" in text
    assert "44.00" in text
    assert "buy" not in text
    assert "sell" not in text


def test_disagreement_panel_on_split():
    split = _cases()["SPLIT"]
    differed = {row["field"] for row in split["dossier"]["disagreements"] if row["status"] == "differ"}
    assert {"decimals", "supply_ui", "freeze_authority", "top_holder_pct"} <= differed
    assert split["dossier"]["facts"]["listing_cross_check"]["status"] == "differ"
    assert any("decimals" in reason for reason in split["reasons"])
    assert any("relative gap" in reason for reason in split["reasons"])


def test_grounding_accepts_shown_precision_and_ignores_time_windows():
    dossier = {
        "facts": {
            "fdv_usd": "2285.5485619286",
            "volume_usd_h24": "168.7585589626",
            "price_usd": "0.0025",
        }
    }
    rounded = validate_memo("FDV is 2285.55 USD and h24 volume is 168.7586.\nWhat would change this verdict\n- none", dossier)
    assert rounded["ok"], rounded["problems"]
    long_raw = validate_memo("FDV is 2285.54856 USD.", dossier)
    assert not long_raw["ok"]
    assert any("significant digits" in problem for problem in long_raw["problems"])
    different = validate_memo("FDV is 2285.50 USD.", dossier)
    assert not different["ok"]
    assert any("2285.50" in problem for problem in different["problems"])
    invented = validate_memo("FDV is 99999 USD.", dossier)
    assert not invented["ok"]
    windows = validate_memo(
        "Recheck 24h and 72h. Price is 0.0025. volume_usd_h24 stays 0.0025.\nWhat would change this verdict\n- none",
        dossier,
    )
    assert windows["ok"], windows["problems"]
    hours = validate_memo("Look again in 24 hours. Price is 0.0025.\nWhat would change this verdict\n- none", dossier)
    assert hours["ok"], hours["problems"]


def _pool_doc(address, base, quote, base_symbol, quote_symbol, reserve, base_price, quote_price):
    return {
        "data": {
            "id": f"solana_{address}",
            "type": "pool",
            "attributes": {
                "address": address,
                "name": f"{base_symbol} / {quote_symbol}",
                "reserve_in_usd": reserve,
                "base_token_price_usd": base_price,
                "quote_token_price_usd": quote_price,
                "volume_usd": {"h24": "10"},
                "fdv_usd": "999",
            },
            "relationships": {
                "base_token": {"data": {"id": f"solana_{base}", "type": "token"}},
                "quote_token": {"data": {"id": f"solana_{quote}", "type": "token"}},
                "dex": {"data": {"id": "raydium", "type": "dex"}},
            },
        },
        "included": [
            {"id": f"solana_{base}", "type": "token", "attributes": {"address": base, "symbol": base_symbol, "name": base_symbol}},
            {"id": f"solana_{quote}", "type": "token", "attributes": {"address": quote, "symbol": quote_symbol, "name": quote_symbol}},
        ],
    }


def test_quote_side_fixture_does_not_substitute_the_base(tmp_path):
    import json
    from pathlib import Path

    from longtail_verdict.sources import select_hit_for_mint

    path = Path(__file__).resolve().parents[1] / "longtail_verdict" / "fixtures" / "quote_side.json"
    loaded = json.loads(path.read_text(encoding="utf-8"))
    hit = select_hit_for_mint(loaded["mint"], loaded["token"], loaded["pools"])
    assert hit is not None
    assert hit.mint == loaded["mint"]
    assert hit.symbol == "USDC"
    assert hit.symbol != "MONERO"
    assert hit.price_usd == "1.00"


def test_analyze_keeps_the_requested_mint_on_either_side(tmp_path):
    import json
    from longtail_verdict.sources import select_hit_for_mint

    usdc = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    monero = "MonoMint111111111111111111111111111111111"
    sol = "So11111111111111111111111111111111111111112"
    quote_side = _pool_doc("PoolMonero", monero, usdc, "MONERO", "USDC", "5000", "0.50", "1.00")
    base_side = _pool_doc("PoolUsdc", usdc, sol, "USDC", "SOL", "900", "1.00", "140")
    token_payload = {
        "data": {
            "attributes": {"address": usdc, "name": "USD Coin", "symbol": "USDC", "price_usd": "1.00", "fdv_usd": "50"},
            "relationships": {"top_pools": {"data": [{"id": "solana_PoolMonero"}, {"id": "solana_PoolUsdc"}]}},
        }
    }
    fixture = {"token": token_payload, "pools": [quote_side, base_side]}
    path = tmp_path / "quote_side.json"
    path.write_text(json.dumps(fixture), encoding="utf-8")
    loaded = json.loads(path.read_text(encoding="utf-8"))
    hit = select_hit_for_mint(usdc, loaded["token"], loaded["pools"])
    assert hit is not None
    assert hit.mint == usdc
    assert hit.symbol == "USDC"
    assert hit.name == "USD Coin"
    assert hit.pool_address == "PoolMonero"
    assert hit.price_usd == "1.00"
    assert hit.quote_mint == monero
    only_quote = select_hit_for_mint(usdc, loaded["token"], [quote_side])
    assert only_quote is not None
    assert only_quote.mint == usdc
    assert only_quote.symbol == "USDC"
    assert only_quote.mint != monero
    assert select_hit_for_mint("not-in-any-pool", loaded["token"], loaded["pools"]) is None


def test_fetch_case_overlaps_requests(monkeypatch):
    import threading
    import time

    from paperdesk.scout import ScoutHit
    from longtail_verdict.config import load_settings
    from longtail_verdict.sources import fetch_case

    state = {"now": 0, "max": 0}
    lock = threading.Lock()

    def slow(*_args, **_kwargs):
        with lock:
            state["now"] += 1
            state["max"] = max(state["max"], state["now"])
        time.sleep(0.08)
        with lock:
            state["now"] -= 1
        return 200, {"data": {"attributes": {}}}, None

    monkeypatch.setattr("longtail_verdict.sources.request_json", slow)
    hit = ScoutHit(
        pool_address="P",
        mint="M",
        quote_mint=None,
        name="N",
        symbol="S",
        quote_symbol=None,
        dex="raydium",
        pool_created_at=None,
        price_usd="1",
        reserve_usd="10",
        volume_usd_h24="1",
        fdv_usd="1",
        source="geckoterminal",
    )
    started = time.perf_counter()
    fetch_case(load_settings(), hit)
    elapsed = time.perf_counter() - started
    assert state["max"] >= 3
    assert elapsed < 0.35


def test_display_and_name_do_not_trip_grounding():
    from longtail_verdict.memo import format_usd

    assert format_usd("882336666.10") == "882.34M"
    dossier = {
        "facts": {
            "name": "Nope Ape",
            "symbol": "NOPE",
            "display": {"fdv_usd": "882.34M", "price_usd": "1.00"},
            "fdv_usd": "882336666.10",
        }
    }
    quoted = validate_memo(
        'Verdict: BLOCK\n"Nope Ape" trades as a name only. CoinGecko fdv is 882.34M.\nWhat would change this verdict\n- none',
        dossier,
    )
    assert quoted["ok"], quoted["problems"]
    bare = validate_memo("Verdict: BLOCK\nthis is an ape. Price is 1.00.", dossier)
    assert not bare["ok"]
    assert any("ape" in problem for problem in bare["problems"])
    raw = validate_memo("FDV is 882336666.10 USD.", dossier)
    assert not raw["ok"]
    exact = validate_memo("FDV display is 882336666.10.", {"facts": {"display": {"fdv_usd": "882336666.10"}}})
    assert exact["ok"] or any("significant digits" not in problem for problem in exact["problems"])
    assert not any("significant digits" in problem for problem in exact["problems"])


def test_memo_postcheck_rejects_long_floats_and_instruction_echo():
    dossier = {"facts": {"display": {"price_usd": "0.0025"}, "price_usd": "0.0024183319286"}}
    long_float = validate_memo("CoinGecko price is 0.0024183319286 USD.", dossier)
    assert not long_float["ok"]
    assert any("significant digits" in problem for problem in long_float["problems"])
    echo = validate_memo("Verdict: READY_FOR_REVIEW or BLOCK. Price is 0.0025.", dossier)
    assert not echo["ok"]
    assert any("instruction" in problem for problem in echo["problems"])
    clean = validate_memo(
        "Verdict: BLOCK\nCoinGecko price is 0.0025 USD.\nWhat would change this verdict\n- none",
        dossier,
    )
    assert clean["ok"], clean["problems"]


def test_memo_names_reason_ids_and_concrete_changes():
    minty = _cases()["MINTY"]
    text = minty["memo"]["text"]
    ids = [note["id"] for note in minty["reason_notes"]]
    assert "mint-authority" in ids
    assert "reserve" in ids
    assert "top-holder" in ids
    assert "Report reasons:" in text
    for rid in ids:
        assert rid in text
    assert "reserve reaches $5,000" in text
    assert "top holder share below 20%" in text
    assert "mint authority revoked" in text
    assert "on-chain mint authority is active" not in text


def test_unknown_reserve_omits_usd_and_reason_ids_have_no_trailing_punctuation():
    from longtail_verdict.memo import compose_memo, reason_id_line, template_summary_text

    summary = template_summary_text(
        symbol="CAT",
        name="Cat",
        pool="pool",
        price=None,
        reserve=None,
        mint_authority="unknown",
        freeze_authority="unknown",
        share=None,
    )
    assert "CoinGecko reserve is unknown" in summary
    assert "unknown USD" not in summary
    line = reason_id_line([{"id": "reserve."}, {"id": "top-holder,"}])
    assert line == "Report reasons: reserve, top-holder"
    memo = compose_memo(
        {"facts": {"onchain": {"holder_source": "unknown"}}},
        verdict="BLOCK",
        notes=[{"id": "reserve.", "change": "reserve reaches $5,000"}],
        warnings=[],
        summary=summary,
    )
    assert "Sources: price/reserve: CoinGecko; mint: Solana RPC; holders: unknown." in memo
    assert memo.split("Report reasons: ", 1)[1].splitlines()[0] == "reserve"


def test_summary_echo_ignores_figures_and_rejects_the_instruction():
    from longtail_verdict.grounding import echoes_prompt
    from longtail_verdict.memo import SUMMARY_SYSTEM, normalize_field_names, summary_prompt

    dossier = _cases()["NORTH"]["dossier"]
    body = summary_prompt(
        dossier,
        ["CoinGecko top_holder_pct 8.40 differs from on-chain top_holder_pct 8.40"],
        notes=[{"id": "top-holder", "change": "the recorded top holder share stays under the limit"}],
    )
    assert "_" not in body
    assert "price_usd" not in body
    assert "top_holder_pct" not in body
    assert "Price:" in body
    assert "Top holder share:" in body
    assert "Supply (CoinGecko / on-chain):" in body
    restated = "CoinGecko top holder share 8.40 differs from on chain top holder share 8.40."
    assert echoes_prompt(restated, body)
    assert not echoes_prompt(restated, SUMMARY_SYSTEM)
    instruction = "Write 2 to 4 sentences of plain prose only."
    assert echoes_prompt(instruction, SUMMARY_SYSTEM)
    rejected = validate_memo(instruction + " Price is 0.0025.", dossier, prompt=SUMMARY_SYSTEM, require_shape=False)
    assert any("echoes the prompt" in problem for problem in rejected["problems"])
    accepted = validate_memo("Price is 0.0025.", dossier, prompt=SUMMARY_SYSTEM, require_shape=False)
    assert not any("echoes the prompt" in problem for problem in accepted["problems"]), accepted["problems"]


def test_live_rejected_summary_normalizes_and_passes():
    """The field-name summary seen on the live run is rewritten, then accepted."""
    from longtail_verdict.memo import SUMMARY_SYSTEM, normalize_field_names

    raw = "price_usd 0.197, reserve_usd 1.37M, top_holder_pct 24.78."
    cleaned = normalize_field_names(raw)
    assert "price_usd" not in cleaned
    assert "reserve_usd" not in cleaned
    assert "top_holder_pct" not in cleaned
    assert "top holder share" in cleaned
    assert "_" not in cleaned
    dossier = {
        "facts": {
            "display": {"price_usd": "0.197", "reserve_usd": "1.37M", "top_holder_pct": "24.78"},
            "price_usd": "0.197",
            "reserve_usd": "1370000",
        }
    }
    result = validate_memo(cleaned, dossier, prompt=SUMMARY_SYSTEM, require_shape=False)
    assert result["ok"], result["problems"]
    leaked = validate_memo("The foo_bar field is 0.197.", dossier, prompt=SUMMARY_SYSTEM, require_shape=False)
    assert any("internal field name" in problem for problem in leaked["problems"])


def test_rejected_live_summaries_now_pass():
    import json
    from pathlib import Path

    from longtail_verdict.memo import SUMMARY_SYSTEM, polish_summary

    path = Path(__file__).resolve().parents[1] / "longtail_verdict" / "fixtures" / "rejected_summaries.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    supply = "6856000000"
    jup = {
        "facts": {
            "display": {"price_usd": "0.197", "reserve_usd": "1.37M"},
            "coingecko": {"supply_ui": supply, "price_usd": "0.197"},
            "onchain": {"supply_ui": supply},
        },
        "disagreements": [
            {"field": "supply_ui", "status": "agree", "coingecko": supply, "onchain": supply}
        ],
    }
    jup_text = polish_summary(saved["jup_supply"])
    jup_check = validate_memo(jup_text, jup, prompt=SUMMARY_SYSTEM, require_shape=False)
    assert jup_check["ok"], jup_check["problems"]
    usdc = {
        "facts": {"display": {}, "coingecko": {"supply_ui": "1000"}, "onchain": {"supply_ui": "900"}},
        "disagreements": [
            {"field": "supply_ui", "status": "differ", "coingecko": "1000", "onchain": "900"}
        ],
    }
    usdc_check = validate_memo(saved["usdc_agree"], usdc, prompt=SUMMARY_SYSTEM, require_shape=False)
    assert usdc_check["ok"], usdc_check["problems"]
    conditional = validate_memo(saved["usdc_conditional"], usdc, prompt=SUMMARY_SYSTEM, require_shape=False)
    assert not any("claims agreement" in problem for problem in conditional["problems"])
    polished = polish_summary(saved["reasons_label"])
    assert "Reasons:" not in polished
    assert " - " not in polished
    assert "6.86B" in polished
    invented = validate_memo(saved["invented"], jup, prompt=SUMMARY_SYSTEM, require_shape=False)
    assert not invented["ok"]
    assert any("12345.67" in problem for problem in invented["problems"])


def test_live_fallbacks_normalize_and_bare_numbers_do_not():
    import json
    from pathlib import Path

    from longtail_verdict.memo import SUMMARY_SYSTEM, polish_summary, summary_prompt
    from longtail_verdict.redact import strip_format_controls
    from longtail_verdict.report import symbol_label

    path = Path(__file__).resolve().parents[1] / "longtail_verdict" / "fixtures" / "live_fallbacks.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    dossier = {
        "facts": {
            "display": {"price_usd": "0.197", "reserve_usd": "1.37M", "top_holder_pct": "24.78"},
            "onchain": {"holder_source": "rugcheck_fallback"},
            "coingecko": {},
        },
        "disagreements": [],
    }
    prompt = summary_prompt(
        dossier,
        ["rugcheck_fallback top holder share 24.78 percent is above the maximum 20 percent"],
    )
    assert "rugcheck_fallback" not in prompt
    assert "coingecko_top_holders" not in prompt
    assert "holder data from rugcheck" in prompt
    for key in ("rugcheck_fallback_summary", "coingecko_top_holders_summary"):
        cleaned = polish_summary(saved[key])
        assert "rugcheck_fallback" not in cleaned
        assert "coingecko_top_holders" not in cleaned
        assert "holder data from" in cleaned
        checked = validate_memo(cleaned, dossier, prompt=SUMMARY_SYSTEM, require_shape=False, require_prose=True)
        assert checked["ok"], checked["problems"]
    leaked = polish_summary(saved["retry_leak"])
    assert "Previous summary rejected" not in leaked
    assert "internal field name" not in leaked
    leaked_check = validate_memo(leaked, dossier, prompt=SUMMARY_SYSTEM, require_shape=False, require_prose=True)
    assert leaked_check["ok"], leaked_check["problems"]
    raw_leak = validate_memo(saved["retry_leak"], dossier, prompt=SUMMARY_SYSTEM, require_shape=False, require_prose=True)
    assert any("retry feedback" in problem for problem in raw_leak["problems"])
    bare = validate_memo(saved["bare_numbers"], dossier, prompt=SUMMARY_SYSTEM, require_shape=False, require_prose=True)
    assert any("not prose" in problem for problem in bare["problems"])
    assert strip_format_controls(saved["bidi_name"]) == "sisirC drazzilB"
    assert "\u202e" not in strip_format_controls(saved["bidi_name"])
    assert saved["bidi_name"].startswith("\u202e")
    spec = saved["repeated_mint"]
    labels = [
        symbol_label(spec["symbol"], spec["mint"], {spec["symbol"]}, pool=pool, repeated_mints={spec["mint"]})
        for pool in spec["pools"]
    ]
    assert labels[0] == "5 (xSGK… / pool C8Gr…)"
    assert labels[1] == "5 (xSGK… / pool D9Hs…)"
    assert labels[0] != labels[1]


def test_pool_timeout_blocks():
    import time

    from paperdesk.scout import ScoutHit
    from longtail_verdict.config import load_settings
    from longtail_verdict.sources import fetch_case

    def slow(*_args, **_kwargs):
        time.sleep(0.3)
        return 200, {"data": {"attributes": {}}}, None

    monkeypatch = None
    import longtail_verdict.sources as sources

    original = sources.request_json
    sources.request_json = slow
    try:
        hit = ScoutHit(
            pool_address="PoolTimeout",
            mint="MintTimeout",
            quote_mint=None,
            name="Timeout",
            symbol="TIME",
            quote_symbol=None,
            dex="raydium",
            pool_created_at=None,
            price_usd=None,
            reserve_usd=None,
            volume_usd_h24=None,
            fdv_usd=None,
            source="geckoterminal",
        )
        extra = fetch_case(load_settings(), hit, timeout_s=0.05)
    finally:
        sources.request_json = original
    assert extra["_timed_out"] is True
    case = research_hit(hit, extra, now=NOW, gates=Gates(), data_mode="live")
    assert case["verdict"] == BLOCK
    assert any("timed out" in reason for reason in case["reasons"])


def test_zero_coingecko_supply_is_not_a_mismatch():
    import copy
    import json
    from pathlib import Path

    from longtail_verdict.memo import summary_prompt
    from longtail_verdict.report import render_daily_markdown

    spec = json.loads(
        (Path(__file__).resolve().parents[1] / "longtail_verdict" / "fixtures" / "zero_supply.json").read_text(
            encoding="utf-8"
        )
    )
    bundle = load_bundle()
    hit = next(item for item in hits_from_bundle(bundle) if item.symbol == "NORTH")
    extra = copy.deepcopy(extra_from_bundle(bundle, hit.mint))
    extra["token"]["data"]["attributes"]["normalized_total_supply"] = spec["normalized_total_supply"]
    extra["token"]["data"]["attributes"]["total_supply"] = spec["total_supply"]
    case = research_hit(hit, extra, now=NOW, gates=Gates(), data_mode="fixtures")
    facts = case["dossier"]["facts"]
    assert facts["coingecko"]["supply_ui"] is None
    assert facts["display"]["supply_coingecko"] == spec["coin_gecko_supply"]
    assert facts["display"]["supply_onchain"] == spec["onchain_display"]
    supply_row = next(row for row in case["dossier"]["disagreements"] if row["field"] == "supply_ui")
    assert supply_row["status"] == "incomplete"
    assert not any("supply" in reason and "differ" in reason for reason in case["reasons"])
    prompt = summary_prompt(case["dossier"], case["reasons"], case["reason_notes"])
    assert "CoinGecko supply: not reported" in prompt
    assert "0.00B" not in prompt
    assert "1000000000" not in prompt
    assert "mismatch" not in prompt.lower()
    claimed = validate_memo(
        "The price is 0.0025 and the reserve is 18420.55. The supply figures differ by a wide margin.",
        case["dossier"],
        prompt="Write 2 to 4 sentences of plain prose only.",
        require_shape=False,
        require_prose=True,
    )
    assert any("supply mismatch" in problem for problem in claimed["problems"])
    case["memo"] = write_memo(case, client=None, use_llm=False)
    brief = render_daily_markdown(
        {
            "generated_at": NOW,
            "mode": "fixtures",
            "coingecko_mode": "fixture",
            "limit": 1,
            "candidates_seen": 1,
            "candidates_checked": 1,
            "cases": [case],
        }
    )
    assert "not reported" in brief
    assert "0.00B" not in brief


def test_supply_reasons_use_display_units_and_plain_labels():
    from longtail_verdict.report import holder_source_label, render_daily_markdown

    split = _cases()["SPLIT"]
    assert any("1.00B" in reason or "500.00B" in reason for reason in split["reasons"])
    assert not any("500000000000" in reason or "supply_ui" in reason for reason in split["reasons"])
    rug = _cases()["MINTY"]
    # MINTY holders come from Solana RPC in the fixture. Force the label helper and a rendered fallback id.
    assert holder_source_label("rugcheck_fallback") == "rugcheck (holder fallback)"
    assert holder_source_label("coingecko_top_holders") == "CoinGecko top holders"
    rug["dossier"]["facts"]["onchain"]["holder_source"] = "rugcheck_fallback"
    rug["reasons"] = ["rugcheck_fallback top holder share 44.00 percent is above the maximum 20 percent"]
    rug["reason_notes"] = [{"id": "top-holder", "text": rug["reasons"][0], "change": "top holder share below 20%"}]
    text = render_daily_markdown(
        {
            "generated_at": NOW,
            "mode": "fixtures",
            "coingecko_mode": "fixture",
            "limit": 1,
            "candidates_seen": 1,
            "candidates_checked": 1,
            "cases": [rug],
        }
    )
    assert "rugcheck (holder fallback)" in text
    assert "`top-holder` rugcheck_fallback" not in text
    assert "rugcheck_fallback" not in text.split("### CoinGecko compared")[0]
    assert rug["dossier"]["facts"]["onchain"]["holder_source"] == "rugcheck_fallback"
    timed = _cases()["NORTH"]
    timed["reasons"] = ["pool reads timed out"]
    timed["reason_notes"] = [{"id": "timeout", "text": "pool reads timed out", "change": "the pool reads finish"}]
    timed_text = render_daily_markdown(
        {
            "generated_at": NOW,
            "mode": "fixtures",
            "coingecko_mode": "fixture",
            "limit": 1,
            "candidates_seen": 1,
            "candidates_checked": 1,
            "cases": [timed],
        }
    )
    assert "`reason` pool reads timed out" not in timed_text
    assert "pool reads timed out" in timed_text


def test_read_deadline_is_one_clock_for_every_request(monkeypatch):
    import time
    import urllib.request

    from longtail_verdict.httputil import read_deadline, request_json

    seen = {}

    def fake_urlopen(req, timeout=0):
        seen["timeout"] = timeout
        raise TimeoutError("stop")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    token = read_deadline.set(time.perf_counter() + 0.4)
    try:
        request_json("https://example.test/pool")
    finally:
        read_deadline.reset(token)
    assert seen["timeout"] <= 0.4


def test_subdollar_price_keeps_three_significant_figures():
    from longtail_verdict.memo import format_usd

    assert format_usd("0.197") == "0.197"
    assert format_usd("0.19748") == "0.197"
    assert format_usd("0.1996") == "0.200"


def test_supply_row_uses_one_unit():
    from longtail_verdict.memo import format_supply_row

    assert format_supply_row("1000000000", "999600000") == ("1.00B", "1.00B")
    assert format_supply_row("500000000000", "500000000") == ("500.00B", "0.50B")


def test_safe_names_hide_a_flagged_symbol_and_keep_the_raw_copy():
    import base64
    import copy
    import json

    from longtail_verdict.redact import is_offensive
    from longtail_verdict.report import render_daily_markdown

    flagged = base64.b64decode("TjFHRzNS").decode()
    leet = base64.b64decode("bmlnZ0A=").decode()
    assert is_offensive(flagged)
    assert is_offensive(leet)
    bundle = load_bundle()
    hit = next(item for item in hits_from_bundle(bundle) if item.symbol == "NORTH")
    extra = copy.deepcopy(extra_from_bundle(bundle, hit.mint))
    extra["token"]["data"]["attributes"]["symbol"] = flagged
    extra["token"]["data"]["attributes"]["name"] = "Example"
    extra["info"]["data"]["attributes"]["symbol"] = flagged
    extra["info"]["data"]["attributes"]["name"] = "Example"
    case = research_hit(hit, extra, now=NOW, gates=Gates(), data_mode="fixtures", safe_names=True)
    assert case["dossier"]["facts"]["symbol"].startswith("[name hidden]")
    assert case["dossier"]["facts"]["name"].startswith("[name hidden]")
    assert flagged not in json.dumps(case["dossier"])
    assert case["raw_identity"]["symbol"] == flagged
    assert case["raw_identity"]["mint"] == hit.mint
    case["memo"] = write_memo(case, client=None, use_llm=False)
    text = render_daily_markdown(
        {
            "generated_at": NOW,
            "mode": "fixtures",
            "coingecko_mode": "fixture",
            "limit": 1,
            "candidates_seen": 1,
            "candidates_checked": 1,
            "safe_names": True,
            "cases": [case],
        }
    )
    assert "[name hidden]" in text
    assert flagged not in text
    assert hit.mint[:4] + "…" in text


def test_duplicate_symbols_get_a_mint_suffix():
    from longtail_verdict.report import render_daily_markdown, symbol_label

    assert symbol_label("SMOKEY", "8A8Pzzzz", {"smokey"}) == "SMOKEY (8A8P…)"
    assert symbol_label("NORTH", "NorthMint", set()) == "NORTH"
    assert (
        symbol_label("5", "xSGKzzzz", {"5"}, pool="C8Grzzzz", repeated_mints={"xSGKzzzz"})
        == "5 (xSGK… / pool C8Gr…)"
    )
    north = _cases()["NORTH"]
    other = {
        "verdict": "BLOCK",
        "memo": north["memo"],
        "reasons": [],
        "reason_notes": [],
        "warnings": [],
        "passed": [],
        "dossier": {
            "facts": {
                **north["dossier"]["facts"],
                "symbol": "NORTH",
                "mint": "8A8Pzzzzzzzz",
                "name": "Other North",
            },
            "disagreements": [],
            "content_sha256": "abc",
            "evidence": [],
        },
    }
    text = render_daily_markdown(
        {
            "generated_at": NOW,
            "mode": "fixtures",
            "coingecko_mode": "fixture",
            "limit": 2,
            "candidates_seen": 2,
            "candidates_checked": 2,
            "cases": [north, other],
        }
    )
    assert "NORTH (Nort…)" in text
    assert "NORTH (8A8P…)" in text


def test_template_memo_has_the_short_shape():
    north = _cases()["NORTH"]
    text = north["memo"]["text"]
    assert text.startswith("Verdict: READY_FOR_REVIEW")
    assert "What would change this verdict" in text
    assert "\n- " in text
    assert "READY_FOR_REVIEW or BLOCK" not in text
    assert "facts.display" not in text


def test_grounding_rejects_invented_numbers_and_trade_words():
    dossier = _cases()["NORTH"]["dossier"]
    invented = validate_memo("The price is 99999 USD.", dossier)
    assert not invented["ok"]
    assert any("99999" in problem for problem in invented["problems"])
    trade = validate_memo("You should buy it.", dossier)
    assert not trade["ok"]
    assert any("trade wording" in problem for problem in trade["problems"])


def test_hash_is_stable_and_judge_blocks_when_gates_are_missing():
    first = _cases()["NORTH"]["dossier"]
    second = _cases()["NORTH"]["dossier"]
    assert first["content_sha256"] == second["content_sha256"]
    bare = {"facts": {"pool_address": "p", "mint": "m", "coingecko": {}, "onchain": {}, "rugcheck": {}, "gates": {}}}
    decision = decide(bare)
    assert decision["verdict"] == BLOCK
    assert any("gate configuration" in reason for reason in decision["reasons"])


def test_token_2022_change_line_names_the_extensions():
    bundle = load_bundle()
    hit = hits_from_bundle(bundle)[0]
    extra = extra_from_bundle(bundle, hit.mint)
    raw = encode_mint_account(supply_raw=10**15, decimals=6)
    extra = dict(extra)
    extra["rpc_mint"] = {
        "jsonrpc": "2.0",
        "result": {
            "value": {
                "data": [base64.b64encode(raw).decode("ascii"), "base64"],
                "owner": TOKEN_2022_PROGRAM,
            }
        },
    }
    case = research_hit(hit, extra, now=NOW, gates=Gates(), data_mode="fixtures")
    expected = (
        "a reviewer confirms the mint's Token-2022 extensions "
        "(e.g. transfer fee, permanent delegate) are absent or harmless"
    )
    assert any(note["change"] == expected for note in case["reason_notes"])
    memo = write_memo(case, client=None, use_llm=False)
    assert memo["grounding"]["ok"], memo["grounding"]
    assert expected in memo["text"]


def test_token_2022_and_missing_account_block():
    bundle = load_bundle()
    hit = hits_from_bundle(bundle)[0]
    extra = extra_from_bundle(bundle, hit.mint)
    raw = encode_mint_account(supply_raw=10**15, decimals=6)
    extra = dict(extra)
    extra["rpc_mint"] = {
        "jsonrpc": "2.0",
        "result": {
            "value": {
                "data": [base64.b64encode(raw).decode("ascii"), "base64"],
                "owner": TOKEN_2022_PROGRAM,
            }
        },
    }
    case = research_hit(hit, extra, now=NOW, gates=Gates(), data_mode="fixtures")
    assert case["verdict"] == BLOCK
    assert any("Token-2022" in reason and "not read" in reason for reason in case["reasons"])

    extra["rpc_mint"] = {"jsonrpc": "2.0", "result": {"value": None}}
    missing = research_hit(hit, extra, now=NOW, gates=Gates(), data_mode="fixtures")
    assert missing["verdict"] == BLOCK
    assert any("mint account is missing" in reason for reason in missing["reasons"])
    assert missing["dossier"]["facts"]["onchain"]["mint_authority"] == "unknown"


def test_rugcheck_holder_fallback_keeps_mint_evidence():
    import copy

    bundle = load_bundle()
    hit = next(item for item in hits_from_bundle(bundle) if item.symbol == "NORTH")
    extra = copy.deepcopy(extra_from_bundle(bundle, hit.mint))
    extra["rpc_holders"] = {"unavailable": True, "reason": "http_429", "status": 429}
    extra["rugcheck"]["topHolders"] = [
        {"address": "A", "pct": "8.40", "insider": False},
        {"address": "B", "pct": "4.00", "insider": False},
        {"address": "C", "pct": "3.50", "insider": False},
        {"address": "D", "pct": "3.20", "insider": False},
        {"address": "E", "pct": "2.80", "insider": False},
        {"address": "F", "pct": "2.40", "insider": False},
        {"address": "G", "pct": "2.10", "insider": False},
        {"address": "H", "pct": "1.80", "insider": False},
        {"address": "I", "pct": "1.60", "insider": False},
        {"address": "J", "pct": "1.40", "insider": False},
    ]
    case = research_hit(hit, extra, now=NOW, gates=Gates(), data_mode="fixtures")
    chain = case["dossier"]["facts"]["onchain"]
    assert chain["holder_source"] == "rugcheck_fallback"
    assert chain["holder_error"] == "http_429"
    assert chain["mint_authority"] == "revoked"
    assert chain["error"] is None
    assert chain["top_holder_pct"] == "8.40"
    assert chain["top10_holder_pct"] == "31.20"
    assert case["verdict"] == READY
    assert any(item.get("id") == "ev-rpc-holders" and item.get("ok") is False for item in case["dossier"]["evidence"])
    rug_evidence = next(item for item in case["dossier"]["evidence"] if item["id"] == "ev-rugcheck")
    assert rug_evidence["payload"]["holder_source"] == "rugcheck_fallback"
    holder_row = next(row for row in case["dossier"]["disagreements"] if row["field"] == "top_holder_pct")
    assert holder_row["right_source"] == "rugcheck_fallback"
    memo = write_memo(case, client=None, use_llm=False)
    assert memo["grounding"]["ok"]
    assert "holders: rugcheck" in memo["text"]
    assert "8.40" in memo["text"]

    extra["rugcheck"]["topHolders"] = []
    blocked = research_hit(hit, extra, now=NOW, gates=Gates(), data_mode="fixtures")
    blocked_chain = blocked["dossier"]["facts"]["onchain"]
    assert blocked_chain["holder_source"] == "unknown"
    assert blocked_chain["top_holder_pct"] is None
    assert blocked_chain["mint_authority"] == "revoked"
    assert blocked["verdict"] == BLOCK
    assert any("top holder share is unknown" in reason for reason in blocked["reasons"])


def test_rpc_unavailable_keeps_the_transport_reason():
    parsed = parse_mint_account({"unavailable": True, "reason": "http_429"})
    assert parsed["ok"] is False
    assert parsed["error"] == "http_429"
    assert parsed["mint_authority"] == "unknown"
    holders = parse_largest_accounts({"unavailable": True, "reason": "http_429"}, supply_raw="1", decimals=6)
    assert holders["ok"] is False
    assert holders["error"] == "http_429"
    assert holders["top_holder_pct"] is None


def test_mint_roundtrip_and_scouts():
    raw = encode_mint_account(supply_raw=123456789, decimals=6, mint_authority=bytes([7]) * 32)
    parsed = parse_mint_account(
        {
            "result": {
                "value": {
                    "data": [base64.b64encode(raw).decode("ascii"), "base64"],
                    "owner": TOKEN_PROGRAM,
                }
            }
        }
    )
    assert parsed["ok"] is True
    assert parsed["mint_authority"] == "active"
    assert parsed["freeze_authority"] == "revoked"
    assert parsed["decimals"] == 6
    assert parsed["supply_raw"] == "123456789"
    pools = {
        "data": [
            {
                "type": "pool",
                "attributes": {
                    "address": "pool",
                    "base_token_price_usd": "1.5",
                    "reserve_in_usd": "10",
                    "volume_usd": {"h24": "3"},
                },
                "relationships": {"base_token": {"data": {"id": "solana_mint", "type": "token"}}},
            }
        ],
        "included": [{"id": "solana_mint", "type": "token", "attributes": {"address": "mint", "symbol": "AAA"}}],
    }
    hits = hits_from_geckoterminal(pools)
    assert len(hits) == 1
    assert hits[0].symbol == "AAA"
    assert hits[0].price_usd == "1.5"
    dex = hits_from_dexscreener(
        {"pairs": [{"chainId": "solana", "pairAddress": "pool", "baseToken": {"address": "mint", "symbol": "AAA"}, "priceUsd": "1.4"}]}
    )
    assert dex[0].source == "dexscreener"
    skipped = hits_from_geckoterminal({"data": [{"attributes": {"address": "x"}, "relationships": {"base_token": {"data": {"id": "eth_abc"}}}}]})
    assert skipped == []
    quoted = hits_from_geckoterminal(
        {
            "data": {
                "id": "solana_PoolMonero",
                "type": "pool",
                "attributes": {"address": "PoolMonero", "quote_token_price_usd": "1.00", "reserve_in_usd": "5"},
                "relationships": {
                    "base_token": {"data": {"id": "solana_MonoMint", "type": "token"}},
                    "quote_token": {"data": {"id": "solana_UsdcMint", "type": "token"}},
                },
            },
            "included": [],
        }
    )
    assert quoted[0].mint == "MonoMint"
    assert quoted[0].quote_mint == "UsdcMint"


def test_embedded_pool_without_token_includes_still_selects_the_quote(monkeypatch):
    from longtail_verdict.config import load_settings
    from longtail_verdict.sources import fetch_hit_for_mint, select_hit_for_mint

    usdc = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    monero = "MonoMint111111111111111111111111111111111"
    bare = {
        "data": {
            "id": "solana_PoolMonero",
            "type": "pool",
            "attributes": {
                "address": "PoolMonero",
                "name": "MONERO / USDC",
                "reserve_in_usd": "5000",
                "base_token_price_usd": "0.50",
                "quote_token_price_usd": "1.00",
                "volume_usd": {"h24": "10"},
            },
            "relationships": {
                "base_token": {"data": {"id": f"solana_{monero}", "type": "token"}},
                "quote_token": {"data": {"id": f"solana_{usdc}", "type": "token"}},
            },
        },
        "included": [],
    }
    token = {
        "data": {
            "attributes": {"address": usdc, "name": "USD Coin", "symbol": "USDC", "price_usd": "1.00"},
            "relationships": {"top_pools": {"data": [{"id": "solana_PoolMonero", "type": "pool"}]}},
        }
    }
    hit = select_hit_for_mint(usdc, token, [bare])
    assert hit is not None
    assert hit.mint == usdc
    assert hit.symbol == "USDC"
    assert hit.quote_mint == monero

    calls = []

    class Fake:
        def token(self, mint, include=None):
            return 200, {"data": token["data"], "included": [bare["data"]]}, None

        def pool(self, address):
            calls.append(address)
            return 200, bare, None

    monkeypatch.setattr("longtail_verdict.sources.CoinGeckoClient", lambda settings, transport: Fake())
    fetched = fetch_hit_for_mint(load_settings(), usdc)
    assert calls == []
    assert fetched.mint == usdc
    assert fetched.symbol == "USDC"


def test_missing_quote_relationship_refetches_the_pool(monkeypatch):
    from longtail_verdict.config import load_settings
    from longtail_verdict.sources import fetch_hit_for_mint

    usdc = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    monero = "MonoMint111111111111111111111111111111111"
    incomplete = {
        "id": "solana_PoolMonero",
        "type": "pool",
        "attributes": {
            "address": "PoolMonero",
            "name": "MONERO / USDC",
            "reserve_in_usd": "8000",
            "base_token_price_usd": "0.50",
            "quote_token_price_usd": "1.00",
            "volume_usd": {"h24": "10"},
        },
        "relationships": {"base_token": {"data": {"id": f"solana_{monero}", "type": "token"}}},
    }
    token = {
        "data": {
            "attributes": {"address": usdc, "name": "USD Coin", "symbol": "USDC", "price_usd": "1.00"},
            "relationships": {"top_pools": {"data": [{"id": "solana_PoolMonero", "type": "pool"}]}},
        },
        "included": [incomplete],
    }
    full = _pool_doc("PoolMonero", monero, usdc, "MONERO", "USDC", "8000", "0.50", "1.00")
    calls = []

    class Fake:
        def token(self, mint, include=None):
            return 200, token, None

        def pool(self, address):
            calls.append(address)
            return 200, full, None

    monkeypatch.setattr("longtail_verdict.sources.CoinGeckoClient", lambda settings, transport: Fake())
    hit = fetch_hit_for_mint(load_settings(), usdc)
    assert calls == ["PoolMonero"]
    assert hit.mint == usdc
    assert hit.symbol == "USDC"
    assert hit.mint != monero


def test_listing_prices_are_display_figures():
    from longtail_verdict.disagreement import listing_cross_check
    from longtail_verdict.pipeline import listing_reason
    from longtail_verdict.report import render_daily_markdown

    raw = "0." + ("1" * 60)
    reason = listing_reason(
        {
            "coingecko_price_usd": raw,
            "dexscreener_price_usd": "0.01",
            "relative_gap": "0.5",
            "block_line": "0.25",
            "status": "differ",
        }
    )
    assert raw not in reason
    assert "0.111" in reason
    gap = listing_cross_check("1.000000000000000000000000000123456789", "1", block_line="0.25")
    assert gap["relative_gap"] is not None
    assert len(gap["relative_gap"]) <= 8
    north = _cases()["NORTH"]
    north["dossier"]["facts"]["listing_cross_check"]["coingecko_price_usd"] = raw
    text = render_daily_markdown(
        {
            "generated_at": NOW,
            "mode": "fixtures",
            "coingecko_mode": "fixture",
            "limit": 1,
            "candidates_seen": 1,
            "candidates_checked": 1,
            "cases": [north],
        }
    )
    assert raw not in text
    assert "0.111" in text


def test_memo_rejects_contradiction_empty_figures_and_duplicate_lines():
    from longtail_verdict.grounding import strip_duplicate_lines

    dossier = _cases()["NORTH"]["dossier"]
    reasons = ["rugcheck flagged insider holders or insider networks"]
    denied = validate_memo(
        "Verdict: BLOCK\nThere is no ruggedness. Price is 0.0025.",
        dossier,
        reasons=reasons,
    )
    assert any("no ruggedness" in problem for problem in denied["problems"])
    quiet = validate_memo("Verdict: BLOCK\nThe checklist failed.", dossier)
    assert any("no figures" in problem for problem in quiet["problems"])
    duped = validate_memo(
        "Verdict: BLOCK\nCoinGecko price is 0.0025 USD.\nCoinGecko price is 0.0025 USD.",
        dossier,
    )
    assert any("duplicate lines" in problem for problem in duped["problems"])
    assert strip_duplicate_lines("Keep\n\nKeep\nNext") == "Keep\n\nNext"
    split = _cases()["SPLIT"]
    agreed = validate_memo(
        "Verdict: BLOCK\nThe supply figures agree. CoinGecko price is 0.01 USD.\nWhat would change this verdict\n- supply is known",
        split["dossier"],
    )
    assert any("claims agreement on supply_ui" in problem for problem in agreed["problems"])
    north = _cases()["NORTH"]
    differed = validate_memo(
        "Verdict: READY_FOR_REVIEW\nThe decimals differ. CoinGecko price is 0.0025 USD.\nWhat would change this verdict\n- none",
        north["dossier"],
    )
    assert any("claims a difference on decimals" in problem for problem in differed["problems"])
    known = validate_memo(
        "Verdict: BLOCK\nTop holder is in top_holder_pct. Price is 0.0025.\nWhat would change this verdict\n- none",
        north["dossier"],
    )
    assert not any("internal field name" in problem for problem in known["problems"])
    leaked = validate_memo(
        "Verdict: BLOCK\nThe foo_bar field is set. Price is 0.0025.\nWhat would change this verdict\n- none",
        north["dossier"],
    )
    assert any("internal field name" in problem for problem in leaked["problems"])
    null_display = validate_memo(
        "Verdict: BLOCK\nThe value from display is null. Price is 0.0025.\nWhat would change this verdict\n- none",
        north["dossier"],
    )
    assert any("internal field name" in problem for problem in null_display["problems"])
    no_heading = validate_memo("Verdict: BLOCK\nCoinGecko price is 0.0025 USD.", north["dossier"])
    assert any("missing heading" in problem for problem in no_heading["problems"])


def _coded(text: str) -> str:
    import base64

    return base64.b64decode(text).decode()


def test_briefs_mask_profanity_and_keep_the_mint():
    from longtail_verdict.redact import mask_profanity
    from longtail_verdict.report import render_daily_markdown

    plain = _coded("ZnVjaw==")
    glued = _coded("QWJjZnVja1hZWjExMQ==")
    name = _coded("RnVjayBDb2lu")
    symbol = _coded("RlVDSw==")
    assert mask_profanity(plain) == "f**k"
    assert mask_profanity(glued) == glued
    north = _cases()["NORTH"]
    mint = north["dossier"]["facts"]["mint"]
    north["dossier"]["facts"]["name"] = name
    north["dossier"]["facts"]["symbol"] = symbol
    north["memo"]["text"] = _coded("RlVDSyBpcyB0aGUgbmFtZS4g") + mint + " stays."
    text = render_daily_markdown(
        {
            "generated_at": NOW,
            "mode": "fixtures",
            "coingecko_mode": "fixture",
            "limit": 1,
            "candidates_seen": 1,
            "candidates_checked": 1,
            "cases": [north],
        }
    )
    assert "[name hidden]" in text
    assert "F**K" in text
    assert plain not in text.lower()
    assert mint in text


def _long_floats(text: str) -> list[str]:
    from longtail_verdict.grounding import NUMBER_RE, significant_digits

    found = []
    for line in text.splitlines():
        for token in NUMBER_RE.findall(line):
            if "." in token and significant_digits(token) > 8:
                found.append(line)
    return found


def test_brief_reasons_use_display_figures():
    from dataclasses import replace

    from longtail_verdict.report import render_daily_html, render_daily_markdown

    bundle = load_bundle()
    hit = next(item for item in hits_from_bundle(bundle) if item.symbol == "NORTH")
    raw = "2993.99940801293"
    hit = replace(hit, reserve_usd=raw)
    extra = extra_from_bundle(bundle, hit.mint)
    extra = {**extra, "pool": {"unavailable": True, "reason": "skipped"}}
    case = research_hit(hit, extra, now=NOW, gates=Gates(), data_mode="fixtures")
    assert case["verdict"] == BLOCK
    assert any("2994.00" in reason for reason in case["reasons"])
    assert raw not in " ".join(case["reasons"])
    case["memo"] = write_memo(case, client=None, use_llm=False)
    report = {
        "generated_at": NOW,
        "mode": "fixtures",
        "coingecko_mode": "fixture",
        "limit": 1,
        "candidates_seen": 1,
        "candidates_checked": 1,
        "cases": [case],
    }
    daily = render_daily_markdown(report)
    html = render_daily_html(report)
    assert raw not in daily
    assert raw not in html
    assert _long_floats(daily) == []
    assert _long_floats(html) == []
    sample = render_daily_markdown(
        {
            "generated_at": NOW,
            "mode": "fixtures",
            "coingecko_mode": "fixture",
            "limit": 3,
            "candidates_seen": 3,
            "candidates_checked": 3,
            "cases": list(_cases().values()),
        }
    )
    assert _long_floats(sample) == []


def test_coingecko_top_holders_are_the_third_holder_source():
    import copy

    bundle = load_bundle()
    hit = next(item for item in hits_from_bundle(bundle) if item.symbol == "NORTH")
    extra = copy.deepcopy(extra_from_bundle(bundle, hit.mint))
    extra["rpc_holders"] = {"unavailable": True, "reason": "http_429", "status": 429}
    extra["rugcheck"]["topHolders"] = []
    extra["top_holders"] = {
        "data": {
            "attributes": {
                "holders": [
                    {"rank": 1, "percentage": "8.40"},
                    {"rank": 2, "percentage": "4.00"},
                ]
            }
        }
    }
    case = research_hit(hit, extra, now=NOW, gates=Gates(), data_mode="fixtures")
    chain = case["dossier"]["facts"]["onchain"]
    assert chain["holder_source"] == "coingecko_top_holders"
    assert chain["top_holder_pct"] == "8.40"
    assert chain["top10_holder_pct"] == "12.40"
    assert chain["mint_authority"] == "revoked"
    assert case["verdict"] == READY
    row = next(item for item in case["dossier"]["disagreements"] if item["field"] == "top_holder_pct")
    assert row["right_source"] == "coingecko_top_holders"
    memo = write_memo(case, client=None, use_llm=False)
    assert memo["grounding"]["ok"], memo["grounding"]
    assert "holders: CoinGecko top holders" in memo["text"]

    extra["top_holders"]["data"]["attributes"]["holders"] = [{"rank": 1, "percentage": "44.00"}]
    blocked = research_hit(hit, extra, now=NOW, gates=Gates(), data_mode="fixtures")
    assert blocked["verdict"] == BLOCK
    assert blocked["dossier"]["facts"]["onchain"]["holder_source"] == "coingecko_top_holders"
    assert any("coingecko_top_holders top holder share" in reason and "44.00" in reason for reason in blocked["reasons"])

    extra["rugcheck"]["topHolders"] = [{"address": "A", "pct": "8.40"}]
    preferred = research_hit(hit, extra, now=NOW, gates=Gates(), data_mode="fixtures")
    assert preferred["dossier"]["facts"]["onchain"]["holder_source"] == "rugcheck_fallback"
