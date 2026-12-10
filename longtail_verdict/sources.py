"""Live reads and recorded fixtures. Live failures stay on the evidence, unfilled."""

from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Optional

from paperdesk.risk import largest_accounts_request, mint_account_request
from paperdesk.scout import ScoutHit, hits_from_geckoterminal

from longtail_verdict.coingecko import CoinGeckoClient
from longtail_verdict.config import Settings
from longtail_verdict.httputil import loads, read_deadline, request_json

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures"


class SourceError(RuntimeError):
    pass


def load_json_file(path: Path) -> Any:
    return loads(path.read_text(encoding="utf-8"))


def load_bundle(path: Optional[Path] = None) -> dict[str, Any]:
    bundle_path = path or (FIXTURE_DIR / "bundle.json")
    data = load_json_file(bundle_path)
    if not isinstance(data, dict):
        raise SourceError("fixture bundle is not an object")
    return data


def hits_from_bundle(bundle: dict[str, Any]) -> list[ScoutHit]:
    return hits_from_geckoterminal(bundle.get("new_pools") or {})


def extra_from_bundle(bundle: dict[str, Any], mint: str) -> dict[str, Any]:
    cases = bundle.get("cases") or {}
    extra = cases.get(mint) or {}
    if not isinstance(extra, dict):
        return {}
    return extra


def _redact(text: Optional[str], secret: str) -> Optional[str]:
    if text is None:
        return None
    if secret:
        return text.replace(secret, "[REDACTED]")
    return text


def _unavailable(status: int, err: Optional[str], secret: str) -> dict[str, Any]:
    reason = _redact(err, secret) or (f"http_{status}" if status else "request_failed")
    return {"unavailable": True, "reason": reason, "status": status}


def _adapt(settings: Settings):
    secret = settings.coingecko_api_key

    def transport(url: str, method: str, headers: Optional[dict[str, str]], body: Optional[dict[str, Any]]):
        status, payload, err = request_json(url, method=method, headers=headers, body=body)
        return status, payload, _redact(err, secret)

    return transport


def _mint_from_rel(pool: dict[str, Any], included: dict[str, dict[str, Any]], side: str) -> Optional[str]:
    rel = ((pool.get("relationships") or {}).get(side) or {}).get("data") or {}
    rel_id = str(rel.get("id") or "")
    item = included.get(rel_id) or {}
    address = ((item.get("attributes") or {}).get("address")) if isinstance(item, dict) else None
    if isinstance(address, str) and address.strip():
        return address.strip()
    if rel_id.startswith("solana_"):
        return rel_id.split("_", 1)[1] or None
    return None


def document_address(document: dict[str, Any]) -> Optional[str]:
    data = document.get("data") if isinstance(document.get("data"), dict) else {}
    attrs = data.get("attributes") if isinstance(data.get("attributes"), dict) else {}
    address = _text_attr(attrs.get("address"))
    if address:
        return address
    pool_id = str(data.get("id") or "")
    if pool_id.startswith("solana_"):
        return pool_id.split("_", 1)[1] or None
    return None


def document_missing_side(document: dict[str, Any]) -> bool:
    """True when the pool document cannot name both the base and the quote mint."""
    hits = hits_from_geckoterminal(document)
    if not hits:
        return True
    return any(not hit.mint or not hit.quote_mint for hit in hits)


def pool_documents_from_token(token_payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Pool documents embedded on a token response. No extra HTTP."""
    included_rows = [row for row in (token_payload.get("included") or []) if isinstance(row, dict)]
    tokens = [row for row in included_rows if row.get("type") == "token"]
    docs = []
    for pool in included_rows:
        if pool.get("type") != "pool":
            continue
        docs.append({"data": pool, "included": tokens})
    return docs


def _reserve(hit: ScoutHit) -> Decimal:
    try:
        return Decimal(str(hit.reserve_usd))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("-1")


def _token_attributes(token_payload: dict[str, Any]) -> dict[str, Any]:
    data = token_payload.get("data") if isinstance(token_payload.get("data"), dict) else {}
    attrs = data.get("attributes") if isinstance(data.get("attributes"), dict) else {}
    return attrs


def _orient_hit(hit: ScoutHit, mint: str, token_attrs: dict[str, Any], pool_attrs: dict[str, Any]) -> Optional[ScoutHit]:
    """Dossier subject is the requested mint, whether it is base or quote."""
    if hit.mint == mint:
        price = pool_attrs.get("base_token_price_usd") or hit.price_usd
        fdv = hit.fdv_usd
        other_mint = hit.quote_mint
        other_symbol = hit.quote_symbol
    elif hit.quote_mint == mint:
        price = pool_attrs.get("quote_token_price_usd") or token_attrs.get("price_usd")
        fdv = token_attrs.get("fdv_usd")
        other_mint = hit.mint
        other_symbol = hit.symbol
    else:
        return None
    return ScoutHit(
        pool_address=hit.pool_address,
        mint=mint,
        quote_mint=other_mint,
        name=_text_attr(token_attrs.get("name")) or (hit.name if hit.mint == mint else None),
        symbol=_text_attr(token_attrs.get("symbol")) or (hit.symbol if hit.mint == mint else None),
        quote_symbol=other_symbol,
        dex=hit.dex,
        pool_created_at=hit.pool_created_at,
        price_usd=_text_attr(price),
        reserve_usd=hit.reserve_usd,
        volume_usd_h24=hit.volume_usd_h24,
        fdv_usd=_text_attr(fdv),
        source=hit.source,
    )


def _text_attr(value: Any) -> Optional[str]:
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    return text or None


def select_hit_for_mint(
    mint: str,
    token_payload: dict[str, Any],
    pool_documents: list[dict[str, Any]],
) -> Optional[ScoutHit]:
    """Highest-reserve pool that contains `mint` as base or quote.

    Returns None when no listed pool contains that mint. Never returns a different token.
    """
    token_attrs = _token_attributes(token_payload)
    best: Optional[ScoutHit] = None
    best_reserve = Decimal("-1")
    for document in pool_documents:
        if not isinstance(document, dict):
            continue
        data = document.get("data") if isinstance(document.get("data"), dict) else {}
        pool_attrs = data.get("attributes") if isinstance(data.get("attributes"), dict) else {}
        for hit in hits_from_geckoterminal(document):
            oriented = _orient_hit(hit, mint, token_attrs, pool_attrs)
            if oriented is None or oriented.mint != mint:
                continue
            reserve = _reserve(oriented)
            if best is None or reserve > best_reserve:
                best = oriented
                best_reserve = reserve
    return best


def fetch_hit_for_mint(settings: Settings, mint: str) -> ScoutHit:
    """One pool that contains `mint`. Raises SourceError instead of substituting a token."""
    client = CoinGeckoClient(settings, _adapt(settings))
    status, payload, err = client.token(mint, include="top_pools")
    if err or not isinstance(payload, dict):
        raise SourceError(_redact(err, settings.coingecko_api_key) or f"token lookup failed with http {status}")
    documents = pool_documents_from_token(payload)
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    wanted = ((data.get("relationships") or {}).get("top_pools") or {}).get("data") or []
    complete_ids = {
        str((doc.get("data") or {}).get("id") or "")
        for doc in documents
        if not document_missing_side(doc)
    }
    missing: list[str] = []
    for doc in documents:
        if document_missing_side(doc):
            address = document_address(doc)
            if address:
                missing.append(address)
    for row in wanted if isinstance(wanted, list) else []:
        pool_id = str((row or {}).get("id") or "")
        if not pool_id or pool_id in complete_ids:
            continue
        address = pool_id.split("_", 1)[1] if pool_id.startswith("solana_") else ""
        if address and address not in missing:
            missing.append(address)

    def _fetch_pool(address: str) -> Optional[dict[str, Any]]:
        pool_status, pool_payload, pool_err = client.pool(address)
        if pool_err or not isinstance(pool_payload, dict):
            return None
        return pool_payload

    if missing:
        with ThreadPoolExecutor(max_workers=min(4, len(missing))) as pool:
            fetched = [document for document in pool.map(_fetch_pool, missing[:8]) if document]
        by_address = {}
        for document in fetched:
            address = document_address(document)
            if address:
                by_address[address] = document
        documents = [
            doc
            for doc in documents
            if not (document_address(doc) in by_address and document_missing_side(doc))
        ]
        documents.extend(by_address.values())
    hit = select_hit_for_mint(mint, payload, documents)
    if hit is None:
        raise SourceError(f"no pool contains mint {mint}; not substituting another token")
    return hit


def pool_document_for_address(payload: dict[str, Any], pool_address: str) -> Optional[dict[str, Any]]:
    """One pool object from a new-pools response, so the scan does not fetch it again."""
    if not isinstance(payload, dict) or not pool_address:
        return None
    rows = payload.get("data")
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list):
        return None
    included = [row for row in (payload.get("included") or []) if isinstance(row, dict)]
    for pool in rows:
        if not isinstance(pool, dict):
            continue
        attrs = pool.get("attributes") if isinstance(pool.get("attributes"), dict) else {}
        if attrs.get("address") == pool_address:
            return {"data": pool, "included": included}
    return None


def fetch_new_pools(settings: Settings) -> tuple[list[ScoutHit], dict[str, Any]]:
    client = CoinGeckoClient(settings, _adapt(settings))
    status, payload, err = client.new_pools()
    if err or not isinstance(payload, dict):
        raise SourceError(_redact(err, settings.coingecko_api_key) or f"new pools failed with http {status}")
    return hits_from_geckoterminal(payload), payload


POOL_TIMEOUT_S = 12.0


def fetch_case(
    settings: Settings,
    hit: ScoutHit,
    *,
    prefill: Optional[dict[str, Any]] = None,
    timeout_s: float = POOL_TIMEOUT_S,
) -> dict[str, Any]:
    """Fetch the reads for one pool. Independent calls run together.

    A pool that is still running after `timeout_s` is marked timed out. Missing
    reads stay unknown, and the verdict is BLOCK.
    """
    client = CoinGeckoClient(settings, _adapt(settings))
    secret = settings.coingecko_api_key
    prefill = prefill or {}

    def grab(status: int, payload: Any, err: Optional[str]) -> Any:
        if err or payload is None:
            return _unavailable(status, err, secret)
        return payload

    jobs: dict[str, Any] = {}
    timings: dict[str, float] = {}
    timing_lock = threading.Lock()

    def _watch(name: str, fn):
        def run():
            started = time.perf_counter()
            try:
                return fn()
            finally:
                with timing_lock:
                    timings[name] = time.perf_counter() - started

        return run

    if "token" not in prefill:
        jobs["token"] = _watch("token", lambda: grab(*client.token(hit.mint)))
    if "info" not in prefill:
        jobs["info"] = _watch("info", lambda: grab(*client.token_info(hit.mint)))
    if "pool" not in prefill:
        jobs["pool"] = _watch("pool", lambda: grab(*client.pool(hit.pool_address)))
    if "top_holders" not in prefill:
        if settings.coingecko_plan == "pro" and settings.coingecko_api_key:
            def _holders() -> Any:
                status, payload, err = client.top_holders(hit.mint)
                if status in {401, 403, 404} or err:
                    return _unavailable(status, err or "top_holders_rejected", secret)
                return payload

            jobs["top_holders"] = _watch("top_holders", _holders)
        else:
            prefill = dict(prefill)
            prefill["top_holders"] = {"unavailable": True, "reason": client.holders_skip_reason()}
    if "dexscreener" not in prefill:
        jobs["dexscreener"] = _watch("dexscreener", lambda: _grab_public(f"https://api.dexscreener.com/latest/dex/tokens/{hit.mint}"))
    if "rugcheck" not in prefill:
        jobs["rugcheck"] = _watch("rugcheck", lambda: _grab_public(f"https://api.rugcheck.xyz/v1/tokens/{hit.mint}/report"))
    if "rpc_mint" not in prefill:
        jobs["rpc_mint"] = _watch("rpc_mint", lambda: _rpc(settings.solana_rpc_url, mint_account_request(hit.mint)))
    if "rpc_holders" not in prefill:
        jobs["rpc_holders"] = _watch(
            "rpc_holders",
            lambda: _rpc(settings.solana_rpc_url, largest_accounts_request(hit.mint), save_failure=True),
        )

    results = dict(prefill)
    timed_out = False
    if jobs:
        deadline_token = read_deadline.set(time.perf_counter() + max(0.0, timeout_s))
        pool = ThreadPoolExecutor(max_workers=min(8, len(jobs)))
        future_map = {pool.submit(fn): name for name, fn in jobs.items()}
        pending = dict(future_map)
        deadline = time.perf_counter() + max(0.0, timeout_s)
        try:
            while pending:
                remaining = deadline - time.perf_counter()
                if remaining <= 0:
                    timed_out = True
                    break
                done, _pending = wait(set(pending), timeout=remaining, return_when=FIRST_COMPLETED)
                if not done:
                    timed_out = True
                    break
                for future in done:
                    name = pending.pop(future)
                    results[name] = future.result()
        finally:
            for future in pending:
                future.cancel()
            pool.shutdown(wait=False, cancel_futures=True)
            read_deadline.reset(deadline_token)
    if timed_out:
        for name in jobs:
            results.setdefault(name, {"unavailable": True, "reason": "timeout"})
    return {
        "token": results.get("token"),
        "info": results.get("info"),
        "pool": results.get("pool"),
        "top_holders": results.get("top_holders"),
        "dexscreener": results.get("dexscreener"),
        "rugcheck": results.get("rugcheck"),
        "rpc_mint": results.get("rpc_mint"),
        "rpc_holders": results.get("rpc_holders"),
        "_timings": timings,
        "_timed_out": timed_out,
    }


def _grab_public(url: str) -> Any:
    status, payload, err = request_json(url)
    if payload is not None and not err:
        return payload
    return _unavailable(status, err, "")


def _rpc(url: str, body: dict[str, Any], *, save_failure: bool = False) -> Any:
    status, payload, err = request_json(url, method="POST", body=body)
    if err or not isinstance(payload, dict):
        record = {"unavailable": True, "reason": err or f"http_{status}", "status": status, "body": request_json.raw_body}
        if save_failure:
            _save_failed_holder_body(record)
        return record
    return payload


def _save_failed_holder_body(record: dict[str, Any]) -> None:
    """Write status and response body when the holder RPC call fails. No headers."""
    raw_dir = os.environ.get("LONGTAIL_RAW_DIR")
    if not raw_dir:
        return
    body = str(record.get("body") or "") or str(record.get("reason") or "")
    for name in ("COINGECKO_API_KEY", "XAVA_API_KEY"):
        secret = os.environ.get(name) or ""
        if secret:
            body = body.replace(secret, "[REDACTED]")
    path = Path(raw_dir)
    path.mkdir(parents=True, exist_ok=True)
    (path / "rpc_holders.json").write_text(
        json.dumps({"status": record.get("status"), "body": body}) + "\n",
        encoding="utf-8",
    )


def fetch_pool_quote(settings: Settings, pool_address: str) -> dict[str, Any]:
    """Later price and reserve for the scoreboard. Missing stays missing."""
    client = CoinGeckoClient(settings, _adapt(settings))
    status, payload, err = client.pool(pool_address)
    if err or not isinstance(payload, dict):
        return {"price_usd": None, "reserve_usd": None, "error": _redact(err, settings.coingecko_api_key) or f"http_{status}"}
    hits = hits_from_geckoterminal(payload)
    if not hits:
        return {"price_usd": None, "reserve_usd": None, "error": "pool_quote_unreadable"}
    return {"price_usd": hits[0].price_usd, "reserve_usd": hits[0].reserve_usd, "error": None}


def load_recheck_fixture(path: Optional[Path] = None) -> dict[str, Any]:
    fixture = path or (FIXTURE_DIR / "recheck.json")
    data = load_json_file(fixture)
    if not isinstance(data, dict):
        raise SourceError("recheck fixture is not an object")
    return data


def load_scoreboard_log(path: Optional[Path] = None) -> list[dict[str, Any]]:
    fixture = path or (FIXTURE_DIR / "scoreboard_log.jsonl")
    rows = []
    for line in fixture.read_text(encoding="utf-8").splitlines():
        if line.strip():
            item = json.loads(line)
            if isinstance(item, dict):
                rows.append(item)
    return rows
