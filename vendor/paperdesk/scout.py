"""Turn listing payloads into pool hits. No verdicts, no invented fields."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Optional


@dataclass
class ScoutHit:
    pool_address: str
    mint: str
    quote_mint: Optional[str]
    name: Optional[str]
    symbol: Optional[str]
    quote_symbol: Optional[str]
    dex: Optional[str]
    pool_created_at: Optional[str]
    price_usd: Optional[str]
    reserve_usd: Optional[str]
    volume_usd_h24: Optional[str]
    fdv_usd: Optional[str]
    source: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _text(value: Any) -> Optional[str]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    if isinstance(value, int):
        return str(value)
    return None


def _included_index(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for item in payload.get("included") or []:
        if isinstance(item, dict) and item.get("id"):
            index[str(item["id"])] = item
    return index


def _rel_id(pool: dict[str, Any], name: str) -> Optional[str]:
    rel = (pool.get("relationships") or {}).get(name) or {}
    data = rel.get("data") or {}
    if isinstance(data, dict) and data.get("id"):
        return str(data["id"])
    return None


def hits_from_geckoterminal(payload: dict[str, Any], *, network: str = "solana") -> list[ScoutHit]:
    """Parse a CoinGecko onchain / GeckoTerminal new-pools or pool document.

    Missing attributes stay None. Pools whose base token is not on `network`
    are skipped. A payload that is not a dict yields an empty list.
    """
    if not isinstance(payload, dict):
        return []
    included = _included_index(payload)
    rows = payload.get("data")
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list):
        return []
    prefix = f"{network}_"
    hits: list[ScoutHit] = []
    for pool in rows:
        if not isinstance(pool, dict) or pool.get("type") not in (None, "pool"):
            continue
        attrs = pool.get("attributes") or {}
        if not isinstance(attrs, dict):
            continue
        address = _text(attrs.get("address"))
        base_id = _rel_id(pool, "base_token")
        if not address or not base_id or not base_id.startswith(prefix):
            continue
        base = included.get(base_id) or {}
        base_attrs = base.get("attributes") or {}
        quote_id = _rel_id(pool, "quote_token")
        quote = included.get(quote_id) if quote_id else {}
        quote_attrs = (quote or {}).get("attributes") or {}
        dex_id = _rel_id(pool, "dex")
        dex_item = included.get(dex_id) if dex_id else None
        dex_name = None
        if isinstance(dex_item, dict):
            dex_name = _text((dex_item.get("attributes") or {}).get("name")) or dex_id
        else:
            dex_name = dex_id
        volume = attrs.get("volume_usd") or {}
        volume_h24 = volume.get("h24") if isinstance(volume, dict) else None
        mint = _text(base_attrs.get("address")) or base_id[len(prefix) :]
        quote_mint = _text(quote_attrs.get("address"))
        if quote_mint is None and quote_id and quote_id.startswith(prefix):
            quote_mint = quote_id[len(prefix) :] or None
        hits.append(
            ScoutHit(
                pool_address=address,
                mint=mint,
                quote_mint=quote_mint,
                name=_text(base_attrs.get("name")) or _name_from_pool(attrs.get("name")),
                symbol=_text(base_attrs.get("symbol")),
                quote_symbol=_text(quote_attrs.get("symbol")),
                dex=dex_name,
                pool_created_at=_text(attrs.get("pool_created_at")),
                price_usd=_text(attrs.get("base_token_price_usd")),
                reserve_usd=_text(attrs.get("reserve_in_usd")),
                volume_usd_h24=_text(volume_h24),
                fdv_usd=_text(attrs.get("fdv_usd")),
                source="geckoterminal",
            )
        )
    return hits


def _name_from_pool(value: Any) -> Optional[str]:
    text = _text(value)
    if not text or " / " not in text:
        return text
    return text.split(" / ", 1)[0].strip() or None


def hits_from_dexscreener(payload: dict[str, Any], *, network: str = "solana") -> list[ScoutHit]:
    """Parse a DexScreener token-pairs payload. Non-matching chains are skipped."""
    if not isinstance(payload, dict):
        return []
    pairs = payload.get("pairs") or []
    if not isinstance(pairs, list):
        return []
    hits: list[ScoutHit] = []
    for pair in pairs:
        if not isinstance(pair, dict):
            continue
        if str(pair.get("chainId") or "").lower() != network:
            continue
        base = pair.get("baseToken") or {}
        quote = pair.get("quoteToken") or {}
        address = _text(pair.get("pairAddress"))
        mint = _text(base.get("address"))
        if not address or not mint:
            continue
        liquidity = pair.get("liquidity") or {}
        volume = pair.get("volume") or {}
        created = pair.get("pairCreatedAt")
        created_text = str(created) if isinstance(created, int) else _text(created)
        hits.append(
            ScoutHit(
                pool_address=address,
                mint=mint,
                quote_mint=_text(quote.get("address")),
                name=_text(base.get("name")),
                symbol=_text(base.get("symbol")),
                quote_symbol=_text(quote.get("symbol")),
                dex=_text(pair.get("dexId")),
                pool_created_at=created_text,
                price_usd=_text(pair.get("priceUsd")),
                reserve_usd=_text(liquidity.get("usd")) if isinstance(liquidity, dict) else None,
                volume_usd_h24=_text(volume.get("h24")) if isinstance(volume, dict) else None,
                fdv_usd=_text(pair.get("fdv")),
                source="dexscreener",
            )
        )
    return hits
