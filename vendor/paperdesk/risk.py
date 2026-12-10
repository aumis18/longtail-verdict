"""Read-only Solana mint, holder, and rugcheck parsing.

The account codec covers the 82-byte SPL mint prefix. It does not interpret
Token-2022 extensions, and it never builds a transaction.
"""

from __future__ import annotations

import base64
from decimal import Decimal, ROUND_HALF_EVEN
from typing import Any, Optional

TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
MINT_LEN = 82


def encode_mint_account(
    *,
    supply_raw: int,
    decimals: int,
    mint_authority: Optional[bytes] = None,
    freeze_authority: Optional[bytes] = None,
    initialized: bool = True,
) -> bytes:
    """Build an 82-byte mint prefix. Used to record RPC fixtures."""
    if not 0 <= decimals <= 255:
        raise ValueError("decimals out of range")
    if supply_raw < 0 or supply_raw >= 2**64:
        raise ValueError("supply out of range")
    return b"".join(
        [
            _coption(mint_authority),
            supply_raw.to_bytes(8, "little"),
            bytes([decimals, 1 if initialized else 0]),
            _coption(freeze_authority),
        ]
    )


def _coption(pubkey: Optional[bytes]) -> bytes:
    if pubkey is None:
        return (0).to_bytes(4, "little") + bytes(32)
    if len(pubkey) != 32:
        raise ValueError("pubkey must be 32 bytes")
    return (1).to_bytes(4, "little") + pubkey


def _read_coption(raw: bytes, offset: int) -> tuple[str, Optional[str]]:
    tag = int.from_bytes(raw[offset : offset + 4], "little")
    pubkey = raw[offset + 4 : offset + 36]
    if tag == 0:
        return "revoked", None
    if tag == 1:
        return "active", pubkey.hex()
    return "unknown", None


def mint_account_request(mint: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getAccountInfo",
        "params": [mint, {"encoding": "base64"}],
    }


def largest_accounts_request(mint: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getTokenLargestAccounts",
        "params": [mint],
    }


def _unknown_mint(error: str) -> dict[str, Any]:
    return {
        "ok": False,
        "error": error,
        "account_found": False,
        "program": "unknown",
        "initialized": None,
        "decimals": None,
        "supply_raw": None,
        "supply_ui": None,
        "mint_authority": "unknown",
        "freeze_authority": "unknown",
        "mint_authority_pubkey": None,
        "freeze_authority_pubkey": None,
    }


def parse_mint_account(response: Any) -> dict[str, Any]:
    """Parse a getAccountInfo JSON-RPC body. Missing data stays unknown."""
    if isinstance(response, dict) and response.get("unavailable"):
        return _unknown_mint(str(response.get("reason") or "rpc_unavailable"))
    if not isinstance(response, dict):
        return _unknown_mint("rpc_response_unreadable")
    if response.get("error"):
        return _unknown_mint("rpc_error")
    value = (response.get("result") or {}).get("value") if isinstance(response.get("result"), dict) else None
    if not value:
        return _unknown_mint("mint_account_missing")
    owner = value.get("owner")
    if owner == TOKEN_PROGRAM:
        program = "spl-token"
    elif owner == TOKEN_2022_PROGRAM:
        program = "token-2022"
    elif isinstance(owner, str) and owner:
        program = "other"
    else:
        program = "unknown"
    data = value.get("data")
    if not (isinstance(data, list) and len(data) >= 2 and data[1] == "base64" and isinstance(data[0], str)):
        parsed = _unknown_mint("mint_data_unreadable")
        parsed["account_found"] = True
        parsed["program"] = program
        return parsed
    try:
        raw = base64.b64decode(data[0], validate=True)
    except Exception:
        parsed = _unknown_mint("mint_data_unreadable")
        parsed["account_found"] = True
        parsed["program"] = program
        return parsed
    if len(raw) < MINT_LEN:
        parsed = _unknown_mint("mint_data_short")
        parsed["account_found"] = True
        parsed["program"] = program
        return parsed
    mint_status, mint_key = _read_coption(raw, 0)
    supply = int.from_bytes(raw[36:44], "little")
    decimals = raw[44]
    initialized = raw[45] == 1
    freeze_status, freeze_key = _read_coption(raw, 46)
    supply_ui = _format_decimal(Decimal(supply) / (Decimal(10) ** decimals))
    ok = initialized and mint_status != "unknown" and freeze_status != "unknown"
    return {
        "ok": ok,
        "error": None if initialized else "mint_not_initialized",
        "account_found": True,
        "program": program,
        "initialized": initialized,
        "decimals": decimals,
        "supply_raw": str(supply),
        "supply_ui": supply_ui,
        "mint_authority": mint_status,
        "freeze_authority": freeze_status,
        "mint_authority_pubkey": mint_key,
        "freeze_authority_pubkey": freeze_key,
    }


def parse_largest_accounts(response: Any, *, supply_raw: Optional[str], decimals: Optional[int]) -> dict[str, Any]:
    """Largest token accounts as a share of mint supply. No share is invented."""
    empty = {
        "ok": False,
        "error": "holders_unavailable",
        "top_holder_pct": None,
        "top10_holder_pct": None,
        "holder_count_returned": 0,
        "accounts": [],
    }
    if isinstance(response, dict) and response.get("unavailable"):
        empty["error"] = str(response.get("reason") or "holders_unavailable")
        return empty
    if not isinstance(response, dict) or response.get("error"):
        empty["error"] = "rpc_error" if isinstance(response, dict) and response.get("error") else "holders_unavailable"
        return empty
    result = response.get("result")
    rows = result.get("value") if isinstance(result, dict) else None
    if not isinstance(rows, list):
        return empty
    if supply_raw is None or decimals is None:
        empty["error"] = "supply_unknown"
        empty["holder_count_returned"] = len(rows)
        return empty
    supply = Decimal(supply_raw)
    if supply <= 0:
        empty["error"] = "supply_zero"
        return empty
    accounts = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        amount = row.get("amount")
        row_decimals = row.get("decimals")
        if isinstance(row_decimals, str) and row_decimals.isdigit():
            row_decimals = int(row_decimals)
        if row_decimals is not None and row_decimals != decimals:
            empty["error"] = "holder_decimals_mismatch"
            return empty
        if not isinstance(amount, (int, str)):
            continue
        try:
            raw_amount = Decimal(str(amount))
        except Exception:
            continue
        ui = raw_amount / (Decimal(10) ** decimals)
        pct = (ui / (supply / (Decimal(10) ** decimals))) * Decimal(100)
        accounts.append(
            {
                "address": row.get("address"),
                "amount_raw": str(int(raw_amount)),
                "amount_ui": _format_decimal(ui),
                "pct": _pct(pct),
            }
        )
    if not accounts:
        empty["error"] = "holders_empty"
        return empty
    accounts.sort(key=lambda item: Decimal(item["amount_raw"]), reverse=True)
    total_pct = sum((Decimal(item["pct"]) for item in accounts), Decimal(0))
    if total_pct > Decimal("100.05"):
        empty["error"] = "holders_exceed_supply"
        empty["accounts"] = accounts
        empty["holder_count_returned"] = len(accounts)
        return empty
    return {
        "ok": True,
        "error": None,
        "top_holder_pct": accounts[0]["pct"],
        "top10_holder_pct": _pct(sum((Decimal(item["pct"]) for item in accounts[:10]), Decimal(0))),
        "holder_count_returned": len(accounts),
        "accounts": accounts,
    }


def _pct(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN), "f")


def _format_decimal(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _rug_authority(payload: dict[str, Any], token: dict[str, Any], key: str) -> str:
    """A present null on a rugcheck report means the authority is unset."""
    if key in payload:
        value = payload.get(key)
        if value is None:
            return "revoked"
        return normalize_authority(value)
    if key in token:
        value = token.get(key)
        if value is None:
            return "revoked"
        return normalize_authority(value)
    return "unknown"


def normalize_authority(value: Any) -> str:
    """Map listing and chain authority fields onto revoked, active, or unknown."""
    if value is None or isinstance(value, bool):
        if value is True:
            return "active"
        return "unknown"
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"", "unknown", "null", "none"}:
            return "unknown"
        if text in {"no", "revoked", "disabled"}:
            return "revoked"
        if text in {"yes", "active"}:
            return "active"
        if len(value.strip()) >= 32:
            return "active"
        return "unknown"
    return "unknown"


def holders_from_rugcheck(payload: Any) -> dict[str, Any]:
    """Top-holder share from a rugcheck report. Used when the RPC holder call fails."""
    empty = {
        "ok": False,
        "error": "rugcheck_holders_unavailable",
        "top_holder_pct": None,
        "top10_holder_pct": None,
        "holder_count_returned": 0,
    }
    if not isinstance(payload, dict) or payload.get("unavailable"):
        if isinstance(payload, dict) and payload.get("reason"):
            empty["error"] = str(payload["reason"])
        return empty
    rows = payload.get("topHolders")
    if not isinstance(rows, list) or not rows:
        return empty
    parsed: list[tuple[Decimal, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or row.get("pct") is None:
            continue
        try:
            parsed.append((Decimal(str(row["pct"])), row.get("address")))
        except Exception:
            continue
    if not parsed:
        return empty
    parsed.sort(key=lambda item: item[0], reverse=True)
    top10 = sum((item[0] for item in parsed[:10]), Decimal(0))
    return {
        "ok": True,
        "error": None,
        "top_holder_pct": _pct(parsed[0][0]),
        "top10_holder_pct": _pct(top10),
        "holder_count_returned": len(parsed),
    }


def parse_rugcheck(payload: Any) -> dict[str, Any]:
    """Summarise a rugcheck report. An error body stays unknown, not clean."""
    unknown = {
        "ok": False,
        "error": "rugcheck_unavailable",
        "rugged": None,
        "score_normalised": None,
        "mint_authority": "unknown",
        "freeze_authority": "unknown",
        "danger_risks": [],
        "warning_risks": [],
        "insider_networks": None,
        "insider_holders": None,
        "cluster_status": "unknown",
    }
    if not isinstance(payload, dict) or payload.get("unavailable") or payload.get("error"):
        if isinstance(payload, dict) and payload.get("reason"):
            unknown["error"] = str(payload["reason"])
        return unknown
    dangers: list[str] = []
    warnings: list[str] = []
    for risk in payload.get("risks") or []:
        if not isinstance(risk, dict):
            continue
        name = str(risk.get("name") or "unnamed risk")
        level = str(risk.get("level") or "").lower()
        if level in {"danger", "critical"} and "lp unlocked" in name.lower():
            warnings.append(name)
        elif level in {"danger", "critical"}:
            dangers.append(name)
        else:
            warnings.append(name)
    networks = payload.get("insiderNetworks") or []
    network_count = len(networks) if isinstance(networks, list) else None
    graph = payload.get("graphInsidersDetected")
    if isinstance(graph, str) and graph.isdigit():
        graph = int(graph)
    holders = payload.get("topHolders") or []
    insider_holders = 0
    if isinstance(holders, list):
        insider_holders = sum(1 for row in holders if isinstance(row, dict) and row.get("insider") is True)
    flagged = bool(dangers) or (network_count or 0) > 0 or (graph or 0) > 0 or insider_holders > 0
    score = payload.get("score_normalised")
    score_text = str(score) if isinstance(score, (int, str)) and not isinstance(score, bool) else None
    token = payload.get("token") if isinstance(payload.get("token"), dict) else {}
    return {
        "ok": True,
        "error": None,
        "rugged": bool(payload.get("rugged")) if payload.get("rugged") is not None else False,
        "score_normalised": score_text,
        "mint_authority": _rug_authority(payload, token, "mintAuthority"),
        "freeze_authority": _rug_authority(payload, token, "freezeAuthority"),
        "danger_risks": dangers,
        "warning_risks": warnings,
        "insider_networks": network_count,
        "insider_holders": insider_holders,
        "cluster_status": "insiders_flagged" if flagged and (insider_holders or network_count or graph) else (
            "none_detected" if network_count == 0 and insider_holders == 0 else "unknown"
        ),
    }
