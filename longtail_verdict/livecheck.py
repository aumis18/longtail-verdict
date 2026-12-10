"""Probe the live read-only endpoints and record status, latency, and row counts.

Nothing here prints a key, a request header, or a response body.
Raw bodies, when kept, go under runs/live/<timestamp>/raw/ and are gitignored.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable, Optional

from paperdesk.risk import largest_accounts_request, mint_account_request
from paperdesk.scout import hits_from_geckoterminal

from longtail_verdict.coingecko import CoinGeckoClient
from longtail_verdict.config import Settings
from longtail_verdict.httputil import request_json

Request = Callable[..., tuple[int, Any, Optional[str]]]


def redact(text: str, *secrets: str) -> str:
    out = text or ""
    for secret in secrets:
        if secret:
            out = out.replace(secret, "[REDACTED]")
    return out


def row_count(name: str, payload: Any) -> int:
    if not isinstance(payload, dict) or payload.get("unavailable"):
        return 0
    if name == "ping":
        return 1 if payload.get("gecko_says") else 0
    if name == "new_pools":
        data = payload.get("data")
        if isinstance(data, list):
            return len(data)
        return 1 if isinstance(data, dict) else 0
    if name in {"token", "token_info", "pool"}:
        return 1 if isinstance(payload.get("data"), dict) else 0
    if name == "top_holders":
        data = payload.get("data")
        attrs = data.get("attributes") if isinstance(data, dict) else None
        holders = attrs.get("holders") if isinstance(attrs, dict) else None
        if isinstance(holders, list):
            return len(holders)
        return 0
    if name == "dexscreener":
        pairs = payload.get("pairs")
        return len(pairs) if isinstance(pairs, list) else 0
    if name == "rugcheck":
        return 1 if payload.get("mint") or payload.get("risks") is not None or payload.get("score") is not None else 0
    if name == "rpc_mint":
        result = payload.get("result")
        value = result.get("value") if isinstance(result, dict) else None
        return 1 if value else 0
    if name == "rpc_holders":
        result = payload.get("result")
        value = result.get("value") if isinstance(result, dict) else None
        return len(value) if isinstance(value, list) else 0
    return 0


def _line(
    name: str,
    status: int,
    latency_ms: int,
    rows: int,
    error: Optional[str],
    secret: str,
    retries: int = 0,
) -> str:
    text = f"{name} status={status} latency_ms={latency_ms} rows={rows} retries={retries}"
    if error:
        safe = redact(error, secret).replace("\n", " ")[:120]
        text += f" error={safe}"
    return text


def _save_failed_rpc_holders(raw_dir: Optional[Path], status: int, err: Optional[str], secret: str) -> None:
    if raw_dir is None:
        return
    from longtail_verdict.httputil import request_json

    body = getattr(request_json, "raw_body", "") or (err or "")
    body = redact(body, secret)
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / "rpc_holders.json").write_text(
        json.dumps({"status": status, "body": body}) + "\n",
        encoding="utf-8",
    )


def _save_raw(raw_dir: Optional[Path], name: str, payload: Any, secret: str) -> None:
    if raw_dir is None or payload is None:
        return
    raw_dir.mkdir(parents=True, exist_ok=True)
    try:
        encoded = json.dumps(payload, sort_keys=True)
    except TypeError:
        encoded = json.dumps({"unserializable": True})
    encoded = redact(encoded, secret)
    (raw_dir / f"{name}.json").write_text(encoded + "\n", encoding="utf-8")


def _call(fn: Callable[[], tuple[int, Any, Optional[str]]]) -> tuple[int, Any, Optional[str], int]:
    started = time.perf_counter()
    status, payload, err = fn()
    latency_ms = int((time.perf_counter() - started) * 1000)
    return status, payload, err, latency_ms


def probe_endpoints(
    settings: Settings,
    *,
    raw_dir: Optional[Path] = None,
    transport: Optional[Request] = None,
    request: Request = request_json,
) -> list[str]:
    """Hit ping and every read the scan and the scoreboard use.

    `transport` replaces the CoinGecko HTTP call. `request` replaces DexScreener,
    rugcheck, and Solana RPC. Tests pass both. A live run leaves them unset.
    """
    secret = settings.coingecko_api_key
    lines: list[str] = [f"coingecko_mode={settings.coingecko_mode}"]

    def cg_transport(url: str, method: str, headers: Optional[dict[str, str]], body: Optional[dict[str, Any]]):
        if transport is not None:
            return transport(url, method, headers, body)
        return request(url, method=method, headers=headers, body=body)

    client = CoinGeckoClient(settings, cg_transport)

    def record(name: str, status: int, payload: Any, err: Optional[str], latency_ms: int) -> None:
        if name == "rpc_holders" and (status >= 400 or err):
            _save_failed_rpc_holders(raw_dir, status, err, secret)
        else:
            _save_raw(raw_dir, name, payload, secret)
        retries = int(getattr(request_json, "retries", 0) or 0)
        lines.append(_line(name, status, latency_ms, row_count(name, payload), err, secret, retries))

    status, payload, err, latency = _call(client.ping)
    record("ping", status, payload, err, latency)

    status, payload, err, latency = _call(lambda: client.new_pools())
    record("new_pools", status, payload, err, latency)
    hits = hits_from_geckoterminal(payload) if isinstance(payload, dict) else []
    hit = hits[0] if hits else None
    if hit is None:
        for name in ("token", "token_info", "pool", "top_holders", "dexscreener", "rugcheck", "rpc_mint", "rpc_holders"):
            lines.append(f"{name} status=skipped latency_ms=0 rows=0 error=no_pool")
        return lines

    status, payload, err, latency = _call(lambda: client.token(hit.mint))
    record("token", status, payload, err, latency)
    status, payload, err, latency = _call(lambda: client.token_info(hit.mint))
    record("token_info", status, payload, err, latency)
    status, payload, err, latency = _call(lambda: client.pool(hit.pool_address))
    record("pool", status, payload, err, latency)
    status, payload, err, latency = _call(lambda: client.top_holders(hit.mint))
    record("top_holders", status, payload, err, latency)

    dex_url = f"https://api.dexscreener.com/latest/dex/tokens/{hit.mint}"
    status, payload, err, latency = _call(lambda: request(dex_url))
    record("dexscreener", status, payload, err, latency)
    rug_url = f"https://api.rugcheck.xyz/v1/tokens/{hit.mint}/report"
    status, payload, err, latency = _call(lambda: request(rug_url))
    record("rugcheck", status, payload, err, latency)
    status, payload, err, latency = _call(
        lambda: request(settings.solana_rpc_url, method="POST", body=mint_account_request(hit.mint))
    )
    record("rpc_mint", status, payload, err, latency)
    status, payload, err, latency = _call(
        lambda: request(settings.solana_rpc_url, method="POST", body=largest_accounts_request(hit.mint))
    )
    record("rpc_holders", status, payload, err, latency)
    return lines
