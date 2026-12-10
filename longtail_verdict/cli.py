"""Command line. `scan` writes a brief. `scoreboard` scores later readings."""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional, Sequence

from longtail_verdict import __version__
from longtail_verdict.config import Settings, load_settings
from longtail_verdict.livecheck import probe_endpoints
from longtail_verdict.llm import MemoClient
from longtail_verdict.pipeline import research_hit, verdict_record, write_memo
from longtail_verdict.report import (
    render_daily_html,
    render_daily_markdown,
    render_scoreboard_html,
    render_scoreboard_markdown,
    symbol_label,
)
from longtail_verdict.scoreboard import fill_rechecks, summarize
from longtail_verdict.sources import (
    SourceError,
    extra_from_bundle,
    fetch_case,
    fetch_hit_for_mint,
    fetch_new_pools,
    fetch_pool_quote,
    hits_from_bundle,
    load_bundle,
    load_recheck_fixture,
    load_scoreboard_log,
    pool_document_for_address,
)


def _now(value: Optional[str]) -> str:
    if value:
        if not value.endswith("Z"):
            raise SystemExit("--now must be an ISO timestamp ending in Z")
        return value
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _read_log(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            item = json.loads(line)
            if isinstance(item, dict):
                rows.append(item)
    return rows


def _write_log(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows)
    path.write_text(text, encoding="utf-8")


def _append_log(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True) + "\n")


def cmd_scan(args: argparse.Namespace, settings: Settings) -> int:
    now = _now(args.now)
    if args.fixtures:
        bundle = load_bundle()
        hits = hits_from_bundle(bundle)
        mode = "fixtures"
        coingecko_mode = "fixture"
    else:
        bundle = None
        mode = "live"
        coingecko_mode = settings.coingecko_mode
        hits = []
        new_pools_payload: dict[str, Any] = {}
        if not getattr(args, "token", None):
            try:
                hits, new_pools_payload = fetch_new_pools(settings)
            except SourceError as exc:
                print(f"Could not read new pools: {exc}", file=sys.stderr)
                return 2
    token = getattr(args, "token", None)
    if token:
        if args.fixtures:
            match = [hit for hit in hits if hit.mint == token]
            if not match:
                print(f"Mint {token} is not in the fixture bundle.", file=sys.stderr)
                return 2
            hits = match
        else:
            try:
                hits = [fetch_hit_for_mint(settings, token)]
            except SourceError as exc:
                print(f"Could not read mint {token}: {exc}", file=sys.stderr)
                return 2
    seen = len(hits)
    selected = hits if token else hits[: max(0, args.limit)]
    client = None if args.no_llm else MemoClient(settings)
    counts = Counter((hit.symbol or "").casefold() for hit in selected if hit.symbol)
    duplicates = {name for name, count in counts.items() if count > 1}
    mint_counts = Counter(hit.mint for hit in selected if hit.mint)
    shared_mints = {mint for mint, count in mint_counts.items() if count > 1}

    def _one(hit):
        label = symbol_label(
            hit.symbol,
            hit.mint,
            duplicates,
            pool=hit.pool_address,
            repeated_mints=shared_mints,
            safe_names=getattr(args, "safe_names", True),
        )
        print(f"checking {label}", flush=True)
        started = time.perf_counter()
        if bundle is not None:
            extra = extra_from_bundle(bundle, hit.mint)
        else:
            prefill = {}
            pooled = pool_document_for_address(new_pools_payload, hit.pool_address)
            if pooled is not None:
                prefill["pool"] = pooled
            extra = fetch_case(settings, hit, prefill=prefill or None)
        fetch_s = time.perf_counter() - started
        case = research_hit(
            hit,
            extra,
            now=now,
            gates=settings.gates,
            data_mode=mode,
            safe_names=getattr(args, "safe_names", True),
        )
        research_s = time.perf_counter() - started - fetch_s
        memo = write_memo(case, client=client, use_llm=not args.no_llm)
        memo_s = time.perf_counter() - started - fetch_s - research_s
        case["memo"] = memo
        record = verdict_record(case, memo, now=now)
        elapsed = time.perf_counter() - started
        print(
            f"checked {label} verdict={case['verdict']} reads={fetch_s:.1f}s memo={memo_s:.1f}s",
            flush=True,
        )
        if getattr(args, "verbose", False):
            steps = dict(extra.get("_timings") or {}) if isinstance(extra, dict) else {}
            steps["fetch"] = fetch_s
            steps["research"] = research_s
            steps["memo"] = memo_s
            ordered = sorted(steps.items(), key=lambda item: item[1], reverse=True)
            detail = " ".join(f"{name}={seconds:.2f}s" for name, seconds in ordered)
            print(f"steps {label} {detail}", flush=True)
        return case, record

    if len(selected) <= 1:
        pairs = [_one(hit) for hit in selected]
    else:
        workers = min(5, len(selected))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            pairs = list(pool.map(_one, selected))
    cases = [pair[0] for pair in pairs]
    records = [pair[1] for pair in pairs]
    report = {
        "generated_at": now,
        "mode": mode,
        "coingecko_mode": coingecko_mode,
        "limit": args.limit,
        "candidates_seen": seen,
        "candidates_checked": len(cases),
        "cases": cases,
        "safe_names": getattr(args, "safe_names", True),
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "daily.md").write_text(render_daily_markdown(report), encoding="utf-8")
    (out / "daily.html").write_text(render_daily_html(report), encoding="utf-8")
    dossier_dir = out / "dossiers"
    dossier_dir.mkdir(exist_ok=True)
    for case in cases:
        digest = case["dossier"]["content_sha256"][:12]
        symbol = case["dossier"]["facts"].get("symbol") or "token"
        safe = "".join(ch if ch.isalnum() else "-" for ch in str(symbol))
        (dossier_dir / f"{safe}-{digest}.json").write_text(
            json.dumps(case["dossier"], indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        identity = case.get("raw_identity")
        if identity and identity.get("mint"):
            raw_dir = out / "raw"
            raw_dir.mkdir(exist_ok=True)
            (raw_dir / f"{identity['mint']}.json").write_text(
                json.dumps(identity, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
    log_path = Path(args.log) if args.log else out / "verdicts.jsonl"
    _append_log(log_path, records)
    ready = sum(1 for case in cases if case["verdict"] == "READY_FOR_REVIEW")
    print(
        f"Wrote {out / 'daily.md'} and {out / 'daily.html'} "
        f"(candidates_seen={seen} candidates_checked={len(cases)} limit={args.limit}; "
        f"{ready} READY_FOR_REVIEW, {len(cases) - ready} BLOCK)."
    )
    print(f"Verdict log: {log_path}")
    return 0


def _cmd_analyze(args: argparse.Namespace, settings: Settings) -> int:
    args.token = args.mint
    args.limit = 1
    return cmd_scan(args, settings)


def cmd_scoreboard(args: argparse.Namespace, settings: Settings) -> int:
    now = _now(args.now)
    if args.fixtures:
        rows = load_scoreboard_log()
        quotes = load_recheck_fixture()
        mode = "fixtures"
    else:
        rows = _read_log(Path(args.log))
        quotes = {}
        mode = "live"
    if args.recheck:
        def quote_for(pool: str) -> dict[str, Any]:
            if args.fixtures:
                found = quotes.get(pool) or {}
                return {
                    "price_usd": found.get("price_usd"),
                    "reserve_usd": found.get("reserve_usd"),
                    "error": None if found else "no fixture quote",
                }
            return fetch_pool_quote(settings, pool)

        fill_rechecks(rows, now=now, quote_for=quote_for)
        if not args.fixtures:
            _write_log(Path(args.log), rows)
    summary = summarize(rows, now=now)
    summary["mode"] = mode
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "scoreboard.md").write_text(render_scoreboard_markdown(summary, rows), encoding="utf-8")
    (out / "scoreboard.html").write_text(render_scoreboard_html(summary, rows), encoding="utf-8")
    if args.fixtures and args.recheck:
        (out / "scoreboard.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=2) + "\n", encoding="utf-8")
    print(
        f"Wrote {out / 'scoreboard.md'} "
        f"(scored {summary['scored']}, hits {summary['hits']}, misses {summary['misses']})."
    )
    print(summary["caveat"])
    return 0


def cmd_live_check(args: argparse.Namespace, settings: Settings) -> int:
    """Probe every live read, then one scan, one scoreboard, and the memo check."""
    import os

    stamp = _now(args.now).replace("-", "").replace(":", "")
    out = Path(args.out) if args.out else Path("runs") / "live" / stamp
    raw = out / "raw"
    out.mkdir(parents=True, exist_ok=True)
    previous_raw = os.environ.get("LONGTAIL_RAW_DIR")
    os.environ["LONGTAIL_RAW_DIR"] = str(raw)
    scan_code = 1
    board_code = 1
    failed_grounding = 0
    try:
        lines = probe_endpoints(settings, raw_dir=raw)
        (out / "probe.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        for line in lines:
            print(line)

        use_llm = not args.no_llm and bool(settings.xava_api_key)
        if args.no_llm:
            print("xava_key=skipped")
        elif settings.xava_api_key:
            print("xava_key=present")
        else:
            print("xava_key=absent")

        scan_args = argparse.Namespace(
            limit=args.limit,
            fixtures=False,
            no_llm=not use_llm,
            out=str(out),
            log=str(out / "verdicts.jsonl"),
            now=args.now,
            verbose=False,
            safe_names=True,
        )
        scan_code = cmd_scan(scan_args, settings)
        rows = _read_log(out / "verdicts.jsonl")
        failed_grounding = 0
        for row in rows:
            source = row.get("memo_source") or "missing"
            ok = "pass" if row.get("grounding_ok") else "fail"
            err = row.get("memo_error")
            suffix = f" error={err}" if err else ""
            print(
                f"memo symbol={row.get('symbol') or 'unknown'} source={source} "
                f"grounding={ok} verdict={row.get('verdict')}{suffix}"
            )
            if not row.get("grounding_ok"):
                failed_grounding += 1

        board_args = argparse.Namespace(
            fixtures=False,
            recheck=True,
            log=str(out / "verdicts.jsonl"),
            out=str(out),
            now=args.now,
        )
        board_code = cmd_scoreboard(board_args, settings)
        print(f"live_check_dir={out}")
    finally:
        if previous_raw is None:
            os.environ.pop("LONGTAIL_RAW_DIR", None)
        else:
            os.environ["LONGTAIL_RAW_DIR"] = previous_raw
    if scan_code != 0 or board_code != 0:
        return scan_code or board_code or 1
    if failed_grounding:
        return 1
    if settings.coingecko_api_key:
        ping = next((line for line in lines if line.startswith("ping ")), "")
        if "status=200" not in ping:
            return 2
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="longtail-verdict",
        description="Read-only research for new Solana pools. Verdicts are READY_FOR_REVIEW or BLOCK.",
    )
    parser.add_argument("--version", action="version", version=f"longtail-verdict {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    scan = sub.add_parser("scan", help="Freeze dossiers and write the daily brief")
    scan.add_argument("--limit", type=int, default=10, help="How many of the new-pool candidates to check")
    scan.add_argument("--token", default=None, help="Check one mint instead of the new-pool list")
    scan.add_argument("--fixtures", action="store_true", help="Use the recorded offline bundle")
    scan.add_argument("--no-llm", action="store_true", help="Write the template memo and do not call a model")
    scan.add_argument("--out", default="out")
    scan.add_argument("--log", default=None, help="Verdict jsonl path. Defaults to OUT/verdicts.jsonl")
    scan.add_argument("--now", default=None, help="ISO time ending in Z, for a reproducible brief")
    scan.add_argument("--verbose", action="store_true", help="Print per-step seconds for each pool")
    scan.add_argument(
        "--safe-names",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Hide a flagged token name or symbol. On by default.",
    )
    scan.set_defaults(func=cmd_scan)

    analyze = sub.add_parser("analyze", help="Run the same checklist on one Solana mint")
    analyze.add_argument("mint", help="Solana mint address")
    analyze.add_argument("--fixtures", action="store_true")
    analyze.add_argument("--no-llm", action="store_true")
    analyze.add_argument("--out", default="out")
    analyze.add_argument("--log", default=None)
    analyze.add_argument("--now", default=None)
    analyze.add_argument("--verbose", action="store_true", help="Print per-step seconds for the mint")
    analyze.add_argument("--safe-names", action=argparse.BooleanOptionalAction, default=True)
    analyze.set_defaults(func=_cmd_analyze)

    board = sub.add_parser("scoreboard", help="Score logged verdicts after 24h and 72h")
    board.add_argument("--fixtures", action="store_true", help="Score the recorded verdict log")
    board.add_argument("--recheck", action="store_true", help="Fill due horizons from a later quote")
    board.add_argument("--log", default="out/verdicts.jsonl")
    board.add_argument("--out", default="out")
    board.add_argument("--now", default=None)
    board.set_defaults(func=cmd_scoreboard)

    live = sub.add_parser("live-check", help="Probe live endpoints, then scan, score, and check the memo")
    live.add_argument("--limit", type=int, default=1, help="Pools in the live scan. Default 1.")
    live.add_argument("--no-llm", action="store_true", help="Skip the memo model even if XAVA_API_KEY is set")
    live.add_argument("--out", default=None, help="Output directory. Default runs/live/<timestamp>")
    live.add_argument("--now", default=None, help="ISO time ending in Z")
    live.set_defaults(func=cmd_live_check)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "limit", 1) < 0:
        parser.error("--limit must be >= 0")
    settings = load_settings()
    return args.func(args, settings)
