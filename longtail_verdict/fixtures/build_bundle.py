"""Write the recorded fixture bundle. Run from the repo root:

PYTHONPATH=.:vendor python3 -m longtail_verdict.fixtures.build_bundle
"""

from __future__ import annotations

import base64
import json
from decimal import Decimal
from pathlib import Path

from paperdesk.risk import TOKEN_PROGRAM, encode_mint_account

HERE = Path(__file__).resolve().parent
QUOTE = "So11111111111111111111111111111111111111112"
HOLDERS_SKIP = "not requested: top holders are an Analyst-plan endpoint and this run uses the demo plan"


def _raw(pct: str, supply_raw: int) -> int:
    return int((Decimal(pct) / Decimal(100)) * Decimal(supply_raw))


def _mint_rpc(raw: bytes) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "context": {"slot": 321},
            "value": {
                "data": [base64.b64encode(raw).decode("ascii"), "base64"],
                "executable": False,
                "lamports": 1461600,
                "owner": TOKEN_PROGRAM,
                "space": len(raw),
            },
        },
    }


def _holders_rpc(rows: list[tuple[str, str]], *, supply_raw: int, decimals: int) -> dict:
    value = []
    for address, pct in rows:
        amount = _raw(pct, supply_raw)
        ui = Decimal(amount) / (Decimal(10) ** decimals)
        value.append(
            {
                "address": address,
                "amount": str(amount),
                "decimals": decimals,
                "uiAmountString": format(ui, "f"),
            }
        )
    return {"jsonrpc": "2.0", "id": 1, "result": {"context": {"slot": 321}, "value": value}}


def _pool(address: str, mint: str, *, name: str, symbol: str, price: str, reserve: str, volume: str, fdv: str, dex: str, created: str) -> dict:
    return {
        "id": f"solana_{address}",
        "type": "pool",
        "attributes": {
            "address": address,
            "name": f"{name} / SOL",
            "pool_created_at": created,
            "base_token_price_usd": price,
            "reserve_in_usd": reserve,
            "fdv_usd": fdv,
            "volume_usd": {"h24": volume},
        },
        "relationships": {
            "base_token": {"data": {"id": f"solana_{mint}", "type": "token"}},
            "quote_token": {"data": {"id": f"solana_{QUOTE}", "type": "token"}},
            "dex": {"data": {"id": dex, "type": "dex"}},
        },
    }


def _token_included(mint: str, name: str, symbol: str) -> dict:
    return {
        "id": f"solana_{mint}",
        "type": "token",
        "attributes": {"address": mint, "name": name, "symbol": symbol, "decimals": 6},
    }


def _token_doc(mint: str, name: str, symbol: str, *, decimals: int, supply_ui: str, supply_raw: str, price: str, fdv: str) -> dict:
    return {
        "data": {
            "id": f"solana_{mint}",
            "type": "token",
            "attributes": {
                "address": mint,
                "name": name,
                "symbol": symbol,
                "decimals": decimals,
                "total_supply": supply_raw,
                "normalized_total_supply": supply_ui,
                "price_usd": price,
                "fdv_usd": fdv,
            },
        }
    }


def _info(mint: str, name: str, symbol: str, *, decimals: int, mint_auth: str, freeze_auth: str, gt: float, holders: int) -> dict:
    return {
        "data": {
            "id": f"solana_{mint}",
            "type": "token",
            "attributes": {
                "address": mint,
                "name": name,
                "symbol": symbol,
                "decimals": decimals,
                "mint_authority": mint_auth,
                "freeze_authority": freeze_auth,
                "gt_score": gt,
                "holders": {"count": holders, "distribution_percentage": None, "last_updated": "2026-12-05T03:19:39Z"},
            },
        }
    }


def _pool_doc(pool: dict, mint: str, name: str, symbol: str) -> dict:
    return {
        "data": pool,
        "included": [
            _token_included(mint, name, symbol),
            {
                "id": f"solana_{QUOTE}",
                "type": "token",
                "attributes": {"address": QUOTE, "name": "Wrapped SOL", "symbol": "SOL", "decimals": 9},
            },
        ],
    }


def _dex(pool: str, mint: str, name: str, symbol: str, price: str) -> dict:
    return {
        "pairs": [
            {
                "chainId": "solana",
                "dexId": "raydium",
                "pairAddress": pool,
                "baseToken": {"address": mint, "name": name, "symbol": symbol},
                "quoteToken": {"address": QUOTE, "symbol": "SOL"},
                "priceUsd": price,
            }
        ]
    }


def main() -> None:
    created = "2026-12-05T03:16:46Z"
    north_mint = "NorthMint11111111111111111111111111111111"
    north_pool = "NorthPool11111111111111111111111111111111"
    minty_mint = "MintkeyMint111111111111111111111111111111"
    minty_pool = "MintkeyPool111111111111111111111111111111"
    split_mint = "SplitMint11111111111111111111111111111111"
    split_pool = "SplitPool11111111111111111111111111111111"
    supply_north = 10**15
    supply_split = 500_000_000 * 10**6

    north_pool_row = _pool(
        north_pool, north_mint, name="Northstar", symbol="NORTH", price="0.0025", reserve="18420.55",
        volume="42000.5", fdv="2500000", dex="raydium", created=created,
    )
    minty_pool_row = _pool(
        minty_pool, minty_mint, name="Mintkey", symbol="MINTY", price="0.0008", reserve="932.54",
        volume="410.2", fdv="800000", dex="pump-fun", created=created,
    )
    split_pool_row = _pool(
        split_pool, split_mint, name="Splitfig", symbol="SPLIT", price="0.01", reserve="22000",
        volume="1500", fdv="5000000000", dex="meteora", created=created,
    )
    included = [
        _token_included(north_mint, "Northstar", "NORTH"),
        _token_included(minty_mint, "Mintkey", "MINTY"),
        _token_included(split_mint, "Splitfig", "SPLIT"),
        {
            "id": f"solana_{QUOTE}",
            "type": "token",
            "attributes": {"address": QUOTE, "name": "Wrapped SOL", "symbol": "SOL", "decimals": 9},
        },
    ]
    north_holders = [
        ("NorthHolderA", "8.40"),
        ("NorthHolderB", "4.00"),
        ("NorthHolderC", "3.50"),
        ("NorthHolderD", "3.20"),
        ("NorthHolderE", "2.80"),
        ("NorthHolderF", "2.40"),
        ("NorthHolderG", "2.10"),
        ("NorthHolderH", "1.80"),
        ("NorthHolderI", "1.60"),
        ("NorthHolderJ", "1.40"),
    ]
    minty_holders = [("MintkeyWhale", "44.00")] + [(f"MintkeyHolder{i}", "0.50") for i in range(1, 10)]
    split_holders = [("SplitHolderA", "12.00")] + [(f"SplitHolder{i}", "2.00") for i in range(1, 10)]

    bundle = {
        "new_pools": {"data": [north_pool_row, minty_pool_row, split_pool_row], "included": included},
        "cases": {
            north_mint: {
                "token": _token_doc(north_mint, "Northstar", "NORTH", decimals=6, supply_ui="1000000000", supply_raw=str(supply_north), price="0.0025", fdv="2500000"),
                "info": _info(north_mint, "Northstar", "NORTH", decimals=6, mint_auth="no", freeze_auth="no", gt=71.5, holders=120),
                "pool": _pool_doc(north_pool_row, north_mint, "Northstar", "NORTH"),
                "top_holders": {"unavailable": True, "reason": HOLDERS_SKIP},
                "dexscreener": _dex(north_pool, north_mint, "Northstar", "NORTH", "0.00248"),
                "rpc_mint": _mint_rpc(encode_mint_account(supply_raw=supply_north, decimals=6)),
                "rpc_holders": _holders_rpc(north_holders, supply_raw=supply_north, decimals=6),
                "rugcheck": {
                    "mint": north_mint,
                    "mintAuthority": None,
                    "freezeAuthority": None,
                    "rugged": False,
                    "score_normalised": 40,
                    "risks": [
                        {
                            "name": "Large Amount of LP Unlocked",
                            "level": "danger",
                            "description": "LP tokens are unlocked.",
                        }
                    ],
                    "insiderNetworks": [],
                    "graphInsidersDetected": 0,
                    "topHolders": [],
                },
            },
            minty_mint: {
                "token": _token_doc(minty_mint, "Mintkey", "MINTY", decimals=6, supply_ui="1000000000", supply_raw=str(supply_north), price="0.0008", fdv="800000"),
                "info": _info(minty_mint, "Mintkey", "MINTY", decimals=6, mint_auth="yes", freeze_auth="no", gt=12.0, holders=18),
                "pool": _pool_doc(minty_pool_row, minty_mint, "Mintkey", "MINTY"),
                "top_holders": {"unavailable": True, "reason": HOLDERS_SKIP},
                "dexscreener": {"unavailable": True, "reason": "dexscreener_not_fetched"},
                "rpc_mint": _mint_rpc(
                    encode_mint_account(supply_raw=supply_north, decimals=6, mint_authority=bytes([0x11]) * 32)
                ),
                "rpc_holders": _holders_rpc(minty_holders, supply_raw=supply_north, decimals=6),
                "rugcheck": {"unavailable": True, "reason": "rugcheck_not_fetched"},
            },
            split_mint: {
                "token": _token_doc(
                    split_mint, "Splitfig", "SPLIT", decimals=9, supply_ui="500000000000", supply_raw="500000000000000000000", price="0.01", fdv="5000000000",
                ),
                "info": _info(split_mint, "Splitfig", "SPLIT", decimals=9, mint_auth="no", freeze_auth="no", gt=33.0, holders=40),
                "pool": _pool_doc(split_pool_row, split_mint, "Splitfig", "SPLIT"),
                "top_holders": {
                    "data": {
                        "id": f"solana_{split_mint}",
                        "type": "top_holder",
                        "attributes": {
                            "holders": [
                                {"rank": 1, "address": "SplitTopHolder", "percentage": "40.00", "amount": "200000000000"}
                            ]
                        },
                    }
                },
                "dexscreener": _dex(split_pool, split_mint, "Splitfig", "SPLIT", "0.004"),
                "rpc_mint": _mint_rpc(
                    encode_mint_account(
                        supply_raw=supply_split,
                        decimals=6,
                        freeze_authority=bytes([0x22]) * 32,
                    )
                ),
                "rpc_holders": _holders_rpc(split_holders, supply_raw=supply_split, decimals=6),
                "rugcheck": {
                    "mint": split_mint,
                    "mintAuthority": None,
                    "freezeAuthority": "22222222222222222222222222222222",
                    "rugged": False,
                    "score_normalised": 20,
                    "risks": [],
                    "insiderNetworks": [],
                    "graphInsidersDetected": 0,
                    "topHolders": [],
                },
            },
        },
    }
    (HERE / "bundle.json").write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")

    log = [
        _log("v-drop", "DROP", "BLOCK", "PoolDropCollapse", "2026-12-02T00:00:00Z", "1.00", "10000"),
        _log("v-stay", "STAY", "BLOCK", "PoolBlockHeld", "2026-12-02T00:00:00Z", "1.00", "10000"),
        _log("v-steady", "STEADY", "READY_FOR_REVIEW", "PoolReadyHeld", "2026-12-02T00:00:00Z", "1.00", "10000"),
        _log("v-fade", "FADE", "READY_FOR_REVIEW", "PoolReadyFade", "2026-12-04T00:00:00Z", "1.00", "8000"),
        _log("v-fresh", "FRESH", "READY_FOR_REVIEW", "PoolTooNew", "2026-12-05T10:00:00Z", "1.00", "9000"),
        _log("v-gone", "GONE", "BLOCK", "PoolUnknown", "2026-12-02T00:00:00Z", "1.00", "7000"),
    ]
    (HERE / "scoreboard_log.jsonl").write_text("".join(json.dumps(row) + "\n" for row in log), encoding="utf-8")
    recheck = {
        "PoolDropCollapse": {"price_usd": "0.10", "reserve_usd": "1000"},
        "PoolBlockHeld": {"price_usd": "0.90", "reserve_usd": "9000"},
        "PoolReadyHeld": {"price_usd": "0.95", "reserve_usd": "11000"},
        "PoolReadyFade": {"price_usd": "0.05", "reserve_usd": "500"},
    }
    (HERE / "recheck.json").write_text(json.dumps(recheck, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {HERE / 'bundle.json'}")


def _log(verdict_id: str, symbol: str, verdict: str, pool: str, at: str, price: str, reserve: str) -> dict:
    return {
        "verdict_id": verdict_id,
        "at": at,
        "pool_address": pool,
        "mint": f"Mint{symbol}",
        "symbol": symbol,
        "name": symbol,
        "verdict": verdict,
        "reasons": ["recorded fixture"],
        "warnings": [],
        "price_usd": price,
        "reserve_usd": reserve,
        "dossier_sha256": "0" * 64,
        "memo_source": "template",
        "grounding_ok": True,
        "rechecks": {},
    }


if __name__ == "__main__":
    main()
