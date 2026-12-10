"""Checklist judge.

The only verdicts are READY_FOR_REVIEW and BLOCK. A missing required fact
blocks. This module does not compare CoinGecko with the chain and it does
not write prose.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

READY = "READY_FOR_REVIEW"
BLOCK = "BLOCK"
VERDICTS = (READY, BLOCK)


def _decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        text = value.strip()
        if not text or text.lower() == "unknown":
            return None
        try:
            return Decimal(text)
        except InvalidOperation:
            return None
    return None


def _gate(gates: dict[str, Any], key: str) -> Decimal | None:
    return _decimal(gates.get(key))


def decide(dossier: dict[str, Any]) -> dict[str, Any]:
    facts = dossier.get("facts") if isinstance(dossier.get("facts"), dict) else {}
    chain = facts.get("onchain") if isinstance(facts.get("onchain"), dict) else {}
    cg = facts.get("coingecko") if isinstance(facts.get("coingecko"), dict) else {}
    rug = facts.get("rugcheck") if isinstance(facts.get("rugcheck"), dict) else {}
    gates = facts.get("gates") if isinstance(facts.get("gates"), dict) else {}
    reasons: list[str] = []
    warnings: list[str] = []
    passed: list[str] = []

    def block(reason: str) -> None:
        reasons.append(reason)

    if not facts.get("pool_address"):
        block("pool address is missing")
    if not facts.get("mint"):
        block("mint address is missing")

    min_reserve = _gate(gates, "min_reserve_usd")
    max_top = _gate(gates, "max_top_holder_pct")
    max_top10 = _gate(gates, "max_top10_holder_pct")
    if min_reserve is None or max_top is None or max_top10 is None:
        block("gate configuration is missing")

    if chain.get("account_found") is not True:
        block("on-chain mint account is missing")
    else:
        program = chain.get("program")
        if program == "token-2022":
            block("This mint is Token-2022. Its extensions are not read here, so the verdict is BLOCK.")
        elif program != "spl-token":
            block("mint program is not the SPL token program")
        if chain.get("initialized") is not True:
            block("mint account is not initialized")
        if chain.get("decimals") is None:
            block("on-chain decimals are unknown")
        if chain.get("supply_ui") is None:
            block("on-chain supply is unknown")

    mint_auth = chain.get("mint_authority")
    freeze_auth = chain.get("freeze_authority")
    if mint_auth == "revoked":
        passed.append("on-chain mint authority is revoked")
    elif mint_auth == "active":
        block("on-chain mint authority is active")
    else:
        block("on-chain mint authority is unknown")
    if freeze_auth == "revoked":
        passed.append("on-chain freeze authority is revoked")
    elif freeze_auth == "active":
        block("on-chain freeze authority is active")
    else:
        block("on-chain freeze authority is unknown")

    reserve = _decimal(cg.get("reserve_usd"))
    if reserve is None:
        block("CoinGecko reserve is unknown")
    elif min_reserve is not None and reserve < min_reserve:
        block(f"CoinGecko reserve {cg.get('reserve_usd')} USD is below the minimum {gates.get('min_reserve_usd')} USD")
    elif min_reserve is not None:
        passed.append(
            f"CoinGecko reserve {cg.get('reserve_usd')} USD meets the minimum {gates.get('min_reserve_usd')} USD"
        )

    if cg.get("price_usd") is None:
        block("CoinGecko price is unknown")
    else:
        passed.append(f"CoinGecko price {cg.get('price_usd')} USD is on the dossier")

    top = _decimal(chain.get("top_holder_pct"))
    top10 = _decimal(chain.get("top10_holder_pct"))
    if top is None:
        block("on-chain top holder share is unknown")
    elif max_top is not None and top > max_top:
        block(
            f"on-chain top holder share {chain.get('top_holder_pct')} percent is above the maximum {gates.get('max_top_holder_pct')} percent"
        )
    elif max_top is not None:
        passed.append(
            f"on-chain top holder share {chain.get('top_holder_pct')} percent is within the maximum {gates.get('max_top_holder_pct')} percent"
        )
    if top10 is None:
        block("on-chain top ten holder share is unknown")
    elif max_top10 is not None and top10 > max_top10:
        block(
            f"on-chain top ten holder share {chain.get('top10_holder_pct')} percent is above the maximum {gates.get('max_top10_holder_pct')} percent"
        )
    elif max_top10 is not None:
        passed.append(
            f"on-chain top ten holder share {chain.get('top10_holder_pct')} percent is within the maximum {gates.get('max_top10_holder_pct')} percent"
        )

    if rug.get("ok") is not True:
        warnings.append(f"rugcheck is unknown ({rug.get('error') or 'not fetched'})")
    else:
        if rug.get("rugged") is True:
            block("rugcheck marked the token as rugged")
        for name in rug.get("danger_risks") or []:
            block(f"rugcheck danger flag: {name}")
        if rug.get("cluster_status") == "insiders_flagged":
            block("rugcheck flagged insider holders or insider networks")
        for name in rug.get("warning_risks") or []:
            warnings.append(f"rugcheck warning: {name}")

    # A blocked token does not get to keep "passed" lines that a reader could
    # mistake for a clean bill. The reasons are the decision.
    verdict = BLOCK if reasons else READY
    if verdict != READY:
        passed = []
    if verdict not in VERDICTS:
        raise RuntimeError("judge produced a verdict outside the allowed pair")
    return {
        "verdict": verdict,
        "reasons": reasons,
        "warnings": warnings,
        "passed": passed,
    }
