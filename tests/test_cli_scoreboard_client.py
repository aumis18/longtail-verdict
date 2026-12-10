"""CLI, scoreboard math, and the CoinGecko header switch. No network."""

from __future__ import annotations

import json
from decimal import Decimal

from longtail_verdict.cli import main
from longtail_verdict.coingecko import CoinGeckoClient
from longtail_verdict.config import ATTRIBUTION, Gates, Settings, load_settings, resolve_coingecko_plan
from longtail_verdict.livecheck import probe_endpoints
from longtail_verdict.llm import MemoClient
from longtail_verdict.scoreboard import classify_outcome, fill_rechecks, score_check, summarize
from longtail_verdict.sources import load_recheck_fixture, load_scoreboard_log


def _settings(**overrides) -> Settings:
    base = dict(
        coingecko_api_key="",
        coingecko_plan="demo",
        solana_rpc_url="https://api.mainnet-beta.solana.com",
        xava_api_key="",
        xava_base_url="https://xavainf.com/v1",
        xava_model="openai/gpt-5-nano",
        xava_max_completion_tokens=4096,
        xava_spend_cap_usd=Decimal("1"),
        gates=Gates(),
    )
    base.update(overrides)
    return Settings(**base)


def test_verbose_prints_a_step_breakdown(tmp_path, capsys):
    code = main(
        [
            "scan",
            "--fixtures",
            "--no-llm",
            "--verbose",
            "--limit",
            "1",
            "--out",
            str(tmp_path / "scan"),
            "--now",
            "2026-12-05T12:00:00Z",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "steps " in out
    assert "research=" in out
    assert "memo=" in out


def test_scan_and_scoreboard_cli(tmp_path):
    scan_out = tmp_path / "scan"
    code = main(
        [
            "scan",
            "--fixtures",
            "--no-llm",
            "--limit",
            "10",
            "--out",
            str(scan_out),
            "--now",
            "2026-12-05T12:00:00Z",
        ]
    )
    assert code == 0
    daily = (scan_out / "daily.md").read_text(encoding="utf-8")
    html = (scan_out / "daily.html").read_text(encoding="utf-8")
    assert "READY_FOR_REVIEW" in daily and "BLOCK" in daily
    assert "Disagreement" in daily
    assert ATTRIBUTION in daily
    assert "Data by CoinGecko" in html and "https://www.coingecko.com/" in html
    assert "buy" not in daily.lower()
    assert "NORTH" in html and "SPLIT" in html
    dossiers = list((scan_out / "dossiers").glob("*.json"))
    assert len(dossiers) == 3
    log = (scan_out / "verdicts.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(log) == 3
    for line in log:
        row = json.loads(line)
        assert row["verdict"] in {"READY_FOR_REVIEW", "BLOCK"}

    board_out = tmp_path / "board"
    code = main(
        [
            "scoreboard",
            "--fixtures",
            "--recheck",
            "--out",
            str(board_out),
            "--now",
            "2026-12-05T12:00:00Z",
        ]
    )
    assert code == 0
    text = (board_out / "scoreboard.md").read_text(encoding="utf-8")
    assert "small sample" in text
    assert "Hits: 2" in text
    assert "Misses: 2" in text
    assert ATTRIBUTION in text
    saved = json.loads((board_out / "scoreboard.json").read_text(encoding="utf-8"))
    assert saved["summary"]["scored"] == 4
    assert saved["summary"]["unscored"] == 1
    assert saved["summary"]["not_due"] == 1


def test_scoreboard_does_not_double_count_a_shared_reading():
    rows = load_scoreboard_log()
    quotes = load_recheck_fixture()

    def quote_for(pool: str):
        found = quotes.get(pool) or {}
        return {
            "price_usd": found.get("price_usd"),
            "reserve_usd": found.get("reserve_usd"),
            "error": None if found else "no fixture quote",
        }

    fill_rechecks(rows, now="2026-12-05T12:00:00Z", quote_for=quote_for)
    fill_rechecks(rows, now="2026-12-05T12:00:00Z", quote_for=quote_for)
    drop = next(row for row in rows if row["symbol"] == "DROP")
    assert drop["rechecks"]["h24"]["reading_id"] == drop["rechecks"]["h72"]["reading_id"]
    assert drop["rechecks"]["h24"]["score"] == "hit"
    fade = next(row for row in rows if row["symbol"] == "FADE")
    assert "h24" in fade["rechecks"] and "h72" not in fade["rechecks"]
    assert fade["rechecks"]["h24"]["score"] == "miss"
    summary = summarize(rows, now="2026-12-05T12:00:00Z")
    assert summary["hits"] == 2
    assert summary["misses"] == 2
    assert summary["readings"] == 5


def test_outcome_labels():
    assert classify_outcome("1.00", "10000", "0.10", "1000") == "collapse"
    assert classify_outcome("1.00", "10000", "0.90", "9000") == "held"
    assert classify_outcome("1.00", "10000", "0.40", "9000") == "mixed"
    assert classify_outcome("1.00", "10000", None, "9000") == "unknown"
    assert score_check("BLOCK", "collapse") == "hit"
    assert score_check("READY_FOR_REVIEW", "held") == "hit"
    assert score_check("BLOCK", "held") == "miss"
    assert score_check("READY_FOR_REVIEW", "collapse") == "miss"
    assert score_check("READY_FOR_REVIEW", "mixed") == "unscored"


def test_api_key_selects_the_pro_api(monkeypatch):
    assert resolve_coingecko_plan("", None) == "public"
    assert resolve_coingecko_plan("analyst", None) == "pro"
    assert resolve_coingecko_plan("analyst", "demo") == "demo"
    monkeypatch.delenv("COINGECKO_PLAN", raising=False)
    monkeypatch.setenv("COINGECKO_API_KEY", "analyst-key-value")
    settings = load_settings()
    assert settings.coingecko_plan == "pro"
    assert settings.coingecko_base_url == "https://pro-api.coingecko.com/api/v3"
    assert settings.coingecko_header_name == "x-cg-pro-api-key"
    monkeypatch.delenv("COINGECKO_API_KEY", raising=False)
    assert load_settings().coingecko_mode == "geckoterminal_public"


def test_probe_prints_status_only(tmp_path):
    secret = "CG-" + ("a" * 24)
    settings = _settings(coingecko_api_key=secret, coingecko_plan="pro")

    def transport(url, method, headers, body):
        assert headers.get("x-cg-pro-api-key") == secret
        assert url.startswith("https://pro-api.coingecko.com/api/v3/")
        if url.endswith("/ping"):
            return 200, {"gecko_says": "(V3) To the Moon!"}, None
        if "new_pools" in url:
            return 200, {
                "data": [
                    {
                        "type": "pool",
                        "attributes": {
                            "address": "PoolAddr",
                            "base_token_price_usd": "1",
                            "reserve_in_usd": "9",
                        },
                        "relationships": {
                            "base_token": {"data": {"id": "solana_MintAddr", "type": "token"}}
                        },
                    }
                ],
                "included": [
                    {
                        "id": "solana_MintAddr",
                        "type": "token",
                        "attributes": {"address": "MintAddr", "symbol": "ZZ"},
                    }
                ],
            }, None
        if "top_holders" in url:
            return 401, {"error": secret}, f"http_401 {secret}"
        if url.endswith("/info"):
            return 200, {"data": {"attributes": {}}}, None
        if "/pools/" in url:
            return 200, {"data": {"type": "pool", "attributes": {"address": "PoolAddr"}}}, None
        return 200, {"data": {"attributes": {}}}, None

    def request(url, method="GET", headers=None, body=None, timeout=20.0):
        if "dexscreener" in url:
            return 200, {"pairs": [{}, {}]}, None
        if "rugcheck" in url:
            return 200, {"mint": "MintAddr", "risks": []}, None
        if method == "POST" and isinstance(body, dict) and body.get("method") == "getAccountInfo":
            return 200, {"result": {"value": {"owner": "prog"}}}, None
        if method == "POST":
            return 200, {"result": {"value": [{}, {}, {}]}}, None
        raise AssertionError(url)

    lines = probe_endpoints(settings, raw_dir=tmp_path, transport=transport, request=request)
    text = "\n".join(lines)
    assert secret not in text
    assert "ping status=200" in text and "rows=1" in text
    assert "new_pools status=200" in text and "rows=1" in text
    assert "top_holders status=401" in text and "[REDACTED]" in text
    assert "dexscreener status=200" in text and "rows=2" in text
    assert "rpc_holders status=200" in text and "rows=3" in text
    raw = (tmp_path / "top_holders.json").read_text(encoding="utf-8")
    assert secret not in raw
    assert "[REDACTED]" in raw


def test_coingecko_headers_and_holder_skip():
    seen = {}

    def transport(url, method, headers, body):
        seen["url"] = url
        seen["headers"] = headers
        seen["method"] = method
        return 200, {"data": []}, None

    demo = CoinGeckoClient(_settings(coingecko_api_key="demo-key", coingecko_plan="demo"), transport)
    demo.new_pools()
    assert seen["headers"]["x-cg-demo-api-key"] == "demo-key"
    assert seen["url"].startswith("https://api.coingecko.com/api/v3/onchain/networks/solana/new_pools")
    status, payload, err = demo.top_holders("Mint")
    assert err is None and payload["unavailable"] is True
    assert "Analyst" in payload["reason"]
    assert seen["url"].startswith("https://api.coingecko.com")

    pro = CoinGeckoClient(_settings(coingecko_api_key="pro-key", coingecko_plan="pro"), transport)
    pro.top_holders("Mint")
    assert seen["headers"]["x-cg-pro-api-key"] == "pro-key"
    assert "pro-api.coingecko.com" in seen["url"]
    assert seen["url"].endswith("/top_holders?holders=10")

    public = CoinGeckoClient(_settings(coingecko_api_key="", coingecko_plan="demo"), transport)
    public.new_pools()
    assert seen["headers"] == {}
    assert seen["url"].startswith("https://api.geckoterminal.com/api/v2/networks/solana/new_pools")


def test_rejected_model_memo_is_replaced_by_the_template(tmp_path, monkeypatch):
    monkeypatch.setenv("XAVA_SPEND_PATH", str(tmp_path / "spend.json"))

    def opener(url, body, headers):
        return json.dumps(
            {
                "choices": [{"message": {"content": "Reserve looks like 99999 USD. You should buy."}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 8},
            }
        ).encode("utf-8")

    from longtail_verdict.pipeline import research_hit, write_memo
    from longtail_verdict.sources import extra_from_bundle, hits_from_bundle, load_bundle

    bundle = load_bundle()
    hit = next(item for item in hits_from_bundle(bundle) if item.symbol == "NORTH")
    case = research_hit(
        hit,
        extra_from_bundle(bundle, hit.mint),
        now="2026-12-05T12:00:00Z",
        gates=Gates(),
        data_mode="fixtures",
    )
    client = MemoClient(_settings(xava_api_key="secret-key"), opener=opener)
    memo = write_memo(case, client=client, use_llm=True)
    assert memo["source"] == "template_grounding_rejected"
    assert memo["grounding"]["ok"] is True
    assert "99999" not in memo["text"]
    assert "buy" not in memo["text"].lower()
    assert memo["rejected_text"]


def test_llm_uses_max_completion_tokens_and_falls_back(tmp_path, monkeypatch):
    monkeypatch.setenv("XAVA_SPEND_PATH", str(tmp_path / "spend.json"))
    captured = {}

    def opener(url, body, headers):
        captured["url"] = url
        captured["body"] = json.loads(body.decode("utf-8"))
        captured["auth"] = headers["Authorization"]
        captured["ua"] = headers.get("User-Agent")
        return json.dumps(
            {
                "choices": [{"message": {"content": "The reserve is 99999 USD. You should buy."}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 12},
            }
        ).encode("utf-8")

    client = MemoClient(_settings(xava_api_key="secret-key"), opener=opener)
    result = client.complete(system="sys", user="user", fallback="template text", purpose="memo:test")
    assert captured["body"]["max_completion_tokens"] == 4096
    assert "temperature" not in captured["body"]
    assert captured["url"] == "https://xavainf.com/v1/chat/completions"
    assert captured["auth"] == "Bearer secret-key"
    assert captured["ua"] == "longtail-verdict/0.1"
    assert result.source == "xava"
    assert "99999" in result.text
    no_key = MemoClient(_settings(xava_api_key=""))
    skipped = no_key.complete(system="sys", user="user", fallback="template text", purpose="memo:test")
    assert skipped.source == "template"
    assert skipped.text == "template text"


def test_grounding_retry_then_template(tmp_path, monkeypatch):
    monkeypatch.setenv("XAVA_SPEND_PATH", str(tmp_path / "spend.json"))
    calls = {"n": 0}

    def opener(url, body, headers):
        calls["n"] += 1
        payload = json.loads(body.decode("utf-8"))
        assert payload["reasoning_effort"] == "low"
        text = "The reserve is 99999 USD." if calls["n"] == 1 else "Still 99999 USD."
        return json.dumps(
            {"choices": [{"message": {"content": text}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 4, "completion_tokens": 4}}
        ).encode("utf-8")

    from longtail_verdict.pipeline import research_hit, verdict_record, write_memo
    from longtail_verdict.sources import extra_from_bundle, hits_from_bundle, load_bundle

    bundle = load_bundle()
    hit = next(item for item in hits_from_bundle(bundle) if item.symbol == "NORTH")
    case = research_hit(hit, extra_from_bundle(bundle, hit.mint), now="2026-12-05T12:00:00Z", gates=Gates(), data_mode="fixtures")
    memo = write_memo(case, client=MemoClient(_settings(xava_api_key="secret-key"), opener=opener), use_llm=True)
    record = verdict_record(case, memo, now="2026-12-05T12:00:00Z")
    assert calls["n"] == 2
    assert memo["source"] == "template_grounding_rejected"
    assert memo["grounding"]["ok"] is True
    assert "99999" not in memo["text"]
    assert record["memo_grounding_problems"]
    assert "99999" in record["memo_error"]
    assert "99999" in record["memo_rejected_text"]
    assert len(record["memo_rejected_text"]) <= 500


def test_echoed_summary_is_retried_once(tmp_path, monkeypatch):
    monkeypatch.setenv("XAVA_SPEND_PATH", str(tmp_path / "spend.json"))
    calls = {"n": 0}

    from longtail_verdict.memo import SUMMARY_SYSTEM
    from longtail_verdict.pipeline import research_hit, write_memo
    from longtail_verdict.sources import extra_from_bundle, hits_from_bundle, load_bundle

    bundle = load_bundle()
    hit = next(item for item in hits_from_bundle(bundle) if item.symbol == "NORTH")
    case = research_hit(
        hit,
        extra_from_bundle(bundle, hit.mint),
        now="2026-12-05T12:00:00Z",
        gates=Gates(),
        data_mode="fixtures",
    )

    def opener(url, body, headers):
        calls["n"] += 1
        text = SUMMARY_SYSTEM if calls["n"] == 1 else "The price is 0.0025 USD and the reserve is 18420.55 USD."
        return json.dumps(
            {"choices": [{"message": {"content": text}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 4, "completion_tokens": 8}}
        ).encode("utf-8")

    memo = write_memo(case, client=MemoClient(_settings(xava_api_key="secret-key"), opener=opener), use_llm=True)
    assert calls["n"] == 2
    assert memo["source"] == "xava"
    assert "Sources: price/reserve: CoinGecko; mint: Solana RPC; holders: Solana RPC." in memo["text"]
    assert "Write 2 to 4 sentences" not in memo["text"]
    assert "The price is 0.0025 USD and the reserve is 18420.55 USD." in memo["text"]


def test_xava_memo_retries_a_contradiction_once(tmp_path, monkeypatch):
    monkeypatch.setenv("XAVA_SPEND_PATH", str(tmp_path / "spend.json"))
    calls = {"n": 0}

    from longtail_verdict.memo import reason_notes
    from longtail_verdict.pipeline import research_hit, write_memo
    from longtail_verdict.sources import extra_from_bundle, hits_from_bundle, load_bundle

    bundle = load_bundle()
    hit = next(item for item in hits_from_bundle(bundle) if item.symbol == "NORTH")
    case = research_hit(
        hit,
        extra_from_bundle(bundle, hit.mint),
        now="2026-12-05T12:00:00Z",
        gates=Gates(),
        data_mode="fixtures",
    )
    case["reasons"] = ["rugcheck flagged insider holders or insider networks"]
    case["reason_notes"] = reason_notes(case["reasons"], case["dossier"]["facts"]["gates"])
    covered = (
        "Verdict: BLOCK\n"
        "CoinGecko price is 0.0025 USD.\n"
        "Report reasons: rugcheck-insider.\n"
        "What would change this verdict\n"
        "- rugcheck insider flag cleared"
    )

    def opener(url, body, headers):
        calls["n"] += 1
        text = "Verdict: BLOCK\nThere is no ruggedness. Price is 0.0025.\nReport reasons: rugcheck-insider." if calls["n"] == 1 else covered
        return json.dumps(
            {"choices": [{"message": {"content": text}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 4, "completion_tokens": 8}}
        ).encode("utf-8")

    memo = write_memo(case, client=MemoClient(_settings(xava_api_key="secret-key"), opener=opener), use_llm=True)
    assert calls["n"] == 2
    assert memo["source"] == "xava"
    assert memo["grounding"]["ok"] is True
    assert "no ruggedness" not in memo["text"]


def test_xava_memo_retries_until_every_reason_id_appears(tmp_path, monkeypatch):
    monkeypatch.setenv("XAVA_SPEND_PATH", str(tmp_path / "spend.json"))
    calls = {"n": 0}

    from longtail_verdict.pipeline import research_hit, write_memo
    from longtail_verdict.sources import extra_from_bundle, hits_from_bundle, load_bundle

    bundle = load_bundle()
    hit = next(item for item in hits_from_bundle(bundle) if item.symbol == "MINTY")
    case = research_hit(
        hit,
        extra_from_bundle(bundle, hit.mint),
        now="2026-12-05T12:00:00Z",
        gates=Gates(),
        data_mode="fixtures",
    )
    ids = ", ".join(note["id"] for note in case["reason_notes"])
    changes = "\n".join(f"- {note['change']}" for note in case["reason_notes"])
    covered = f"Verdict: BLOCK\nReport reasons: {ids}.\nWhat would change this verdict\n{changes}"

    def opener(url, body, headers):
        calls["n"] += 1
        text = "Verdict: BLOCK\nNo ids here." if calls["n"] == 1 else covered
        return json.dumps(
            {"choices": [{"message": {"content": text}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 4, "completion_tokens": 8}}
        ).encode("utf-8")

    memo = write_memo(case, client=MemoClient(_settings(xava_api_key="secret-key"), opener=opener), use_llm=True)
    assert calls["n"] == 2
    assert memo["source"] == "xava"
    assert memo["grounding"]["ok"] is True
    for note in case["reason_notes"]:
        assert note["id"] in memo["text"]


def test_empty_completion_retries_once_on_length(tmp_path, monkeypatch):
    monkeypatch.setenv("XAVA_SPEND_PATH", str(tmp_path / "spend.json"))
    calls = {"n": 0}

    def opener(url, body, headers):
        calls["n"] += 1
        if calls["n"] == 1:
            message = {"content": ""}
            finish = "length"
        else:
            message = {"content": "Reserve is within the recorded figure."}
            finish = "stop"
        return json.dumps(
            {"choices": [{"message": message, "finish_reason": finish}], "usage": {"prompt_tokens": 3, "completion_tokens": 3}}
        ).encode("utf-8")

    client = MemoClient(_settings(xava_api_key="secret-key"), opener=opener)
    result = client.complete(system="sys", user="user", fallback="template text", purpose="memo:test")
    assert calls["n"] == 2
    assert result.source == "xava"
    assert result.text.startswith("Reserve")

    calls["n"] = 0

    def always_empty(url, body, headers):
        calls["n"] += 1
        return json.dumps(
            {"choices": [{"message": {"content": ""}, "finish_reason": "length"}], "usage": {"prompt_tokens": 2, "completion_tokens": 4096}}
        ).encode("utf-8")

    failed = MemoClient(_settings(xava_api_key="secret-key"), opener=always_empty).complete(
        system="sys", user="user", fallback="template text", purpose="memo:test"
    )
    assert calls["n"] == 2
    assert failed.source == "template_error"
    assert failed.text == "template text"
    assert "finish=length" in (failed.error or "")


def test_user_agent_and_memo_error_are_visible(tmp_path, monkeypatch):
    import io
    import urllib.error
    import urllib.request

    from longtail_verdict.httputil import request_json
    from longtail_verdict.pipeline import research_hit, verdict_record, write_memo
    from longtail_verdict.sources import extra_from_bundle, hits_from_bundle, load_bundle

    captured = {}

    class _Response:
        status = 200

        def read(self):
            return b'{"ok": true}'

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def fake_urlopen(req, timeout=0):
        captured["pairs"] = req.header_items()
        captured["ua"] = req.get_header("User-agent")
        return _Response()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    status, _payload, err = request_json("https://example.test/ping")
    assert status == 200 and err is None
    headers = {key.lower(): value for key, value in captured["pairs"]}
    assert captured["ua"] == "longtail-verdict/0.1"
    assert headers["user-agent"] == "longtail-verdict/0.1"
    assert all("python-urllib" not in value.lower() for value in headers.values())

    monkeypatch.setenv("XAVA_SPEND_PATH", str(tmp_path / "spend.json"))
    secret = "xk_live_" + ("b" * 12)

    def opener(url, body, headers):
        assert headers["User-Agent"] == "longtail-verdict/0.1"
        raise urllib.error.HTTPError(
            url,
            403,
            "Forbidden",
            hdrs={"Set-Cookie": "secret-cookie"},
            fp=io.BytesIO(b"<html>error code: 1010</html>"),
        )

    bundle = load_bundle()
    hit = next(item for item in hits_from_bundle(bundle) if item.symbol == "NORTH")
    case = research_hit(
        hit,
        extra_from_bundle(bundle, hit.mint),
        now="2026-12-05T12:00:00Z",
        gates=Gates(),
        data_mode="fixtures",
    )
    client = MemoClient(_settings(xava_api_key=secret), opener=opener)
    memo = write_memo(case, client=client, use_llm=True)
    record = verdict_record(case, memo, now="2026-12-05T12:00:00Z")
    assert memo["source"] == "template_error"
    assert memo["grounding"]["ok"] is True
    assert record["memo_error"] == "http_403 error code: 1010"
    assert secret not in record["memo_error"]
    assert "Set-Cookie" not in record["memo_error"]
    assert "secret-cookie" not in record["memo_error"]


def test_transient_http_retries_and_ping_can_recover(monkeypatch):
    import io
    import urllib.error
    import urllib.request

    from longtail_verdict.httputil import request_json

    calls = {"n": 0}
    delays = []

    class _Ok:
        status = 200

        def read(self):
            return b'{"gecko_says":"ok"}'

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def urlopen(req, timeout=0):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.URLError("UNEXPECTED_EOF_WHILE_READING")
        return _Ok()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    status, payload, err = request_json("https://example.test/ping", sleeper=delays.append)
    assert status == 200 and err is None
    assert payload["gecko_says"] == "ok"
    assert request_json.retries == 1
    assert delays == [0.3]
    ping_line = f"ping status={status} latency_ms=1 rows=1 retries={request_json.retries}"
    assert "status=200" in ping_line

    calls["n"] = 0

    def only_500(req, timeout=0):
        calls["n"] += 1
        if calls["n"] < 3:
            raise urllib.error.HTTPError("https://example.test/ping", 500, "err", hdrs={}, fp=io.BytesIO(b"busy"))
        return _Ok()

    monkeypatch.setattr(urllib.request, "urlopen", only_500)
    status, _payload, err = request_json("https://example.test/ping", sleeper=lambda _s: None)
    assert status == 200 and err is None
    assert calls["n"] == 3
    assert request_json.retries == 2

    calls["n"] = 0

    def not_found(req, timeout=0):
        calls["n"] += 1
        raise urllib.error.HTTPError("https://example.test/ping", 404, "missing", hdrs={}, fp=io.BytesIO(b"no"))

    monkeypatch.setattr(urllib.request, "urlopen", not_found)
    status, _payload, err = request_json("https://example.test/ping", sleeper=lambda _s: None)
    assert status == 404
    assert calls["n"] == 1
    assert request_json.retries == 0
    assert err and err.startswith("http_404")


def test_scan_reports_candidates_and_analyze_one_mint(tmp_path, capsys):
    code = main(
        [
            "scan",
            "--fixtures",
            "--no-llm",
            "--limit",
            "2",
            "--out",
            str(tmp_path / "scan"),
            "--now",
            "2026-12-05T12:00:00Z",
        ]
    )
    assert code == 0
    printed = capsys.readouterr().out
    assert "candidates_seen=3" in printed
    assert "candidates_checked=2" in printed
    assert "limit=2" in printed
    text = (tmp_path / "scan" / "daily.md").read_text(encoding="utf-8")
    assert "Candidates seen: 3" in text
    assert "Candidates checked: 2" in text

    from longtail_verdict.sources import hits_from_bundle, load_bundle

    mint = hits_from_bundle(load_bundle())[0].mint
    code = main(
        [
            "analyze",
            mint,
            "--fixtures",
            "--no-llm",
            "--out",
            str(tmp_path / "one"),
            "--now",
            "2026-12-05T12:00:00Z",
        ]
    )
    assert code == 0
    one = (tmp_path / "one" / "daily.md").read_text(encoding="utf-8")
    assert "Candidates checked: 1" in one
    assert "Verdict: READY_FOR_REVIEW" in one
    assert "What would change this verdict" in one
    missing = main(["analyze", "not-a-fixture-mint", "--fixtures", "--no-llm", "--out", str(tmp_path / "missing")])
    assert missing == 2


def test_source_has_no_signing_surface():
    from pathlib import Path

    banned = ("sendTransaction", "Keypair(", "sign_transaction", "private_key", "solders")
    root = Path(__file__).resolve().parents[1]
    files = list((root / "longtail_verdict").rglob("*.py")) + list((root / "vendor").rglob("*.py"))
    blob = "\n".join(path.read_text(encoding="utf-8") for path in files)
    for word in banned:
        assert word not in blob
