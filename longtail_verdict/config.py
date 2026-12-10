"""Environment configuration. Keys are read here and never written to disk."""

from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal


DEFAULT_XAVA_BASE_URL = "https://xavainf.com/v1"
DEFAULT_MODEL = "openai/gpt-5-nano"
DEFAULT_MAX_COMPLETION_TOKENS = 8192
DEFAULT_SPEND_CAP_USD = Decimal("1")
MAX_SPEND_CAP_USD = Decimal("5")
DEFAULT_SOLANA_RPC = "https://api.mainnet-beta.solana.com"

ATTRIBUTION = "Data by CoinGecko — https://www.coingecko.com/"


@dataclass(frozen=True)
class Gates:
    min_reserve_usd: str = "5000"
    max_top_holder_pct: str = "20"
    max_top10_holder_pct: str = "50"
    supply_rel_tolerance: str = "0.01"
    holder_pct_tolerance: str = "2"
    listing_price_rel_block: str = "0.25"

    def as_dict(self) -> dict[str, str]:
        return {
            "min_reserve_usd": self.min_reserve_usd,
            "max_top_holder_pct": self.max_top_holder_pct,
            "max_top10_holder_pct": self.max_top10_holder_pct,
            "supply_rel_tolerance": self.supply_rel_tolerance,
            "holder_pct_tolerance": self.holder_pct_tolerance,
            "listing_price_rel_block": self.listing_price_rel_block,
        }


@dataclass(frozen=True)
class Settings:
    coingecko_api_key: str
    coingecko_plan: str
    solana_rpc_url: str
    xava_api_key: str
    xava_base_url: str
    xava_model: str
    xava_max_completion_tokens: int
    xava_spend_cap_usd: Decimal
    gates: Gates

    @property
    def coingecko_header_name(self) -> str:
        if self.coingecko_plan == "demo":
            return "x-cg-demo-api-key"
        return "x-cg-pro-api-key"

    @property
    def coingecko_base_url(self) -> str:
        if not self.coingecko_api_key or self.coingecko_plan == "public":
            return "https://api.geckoterminal.com/api/v2"
        if self.coingecko_plan == "demo":
            return "https://api.coingecko.com/api/v3"
        return "https://pro-api.coingecko.com/api/v3"

    @property
    def coingecko_mode(self) -> str:
        if not self.coingecko_api_key or self.coingecko_plan == "public":
            return "geckoterminal_public"
        if self.coingecko_plan == "demo":
            return "coingecko_demo"
        return "coingecko_pro"


def _cap(raw: str | None) -> Decimal:
    if not raw:
        return DEFAULT_SPEND_CAP_USD
    try:
        value = Decimal(raw)
    except Exception:
        return DEFAULT_SPEND_CAP_USD
    if value < 0:
        return Decimal("0")
    if value > MAX_SPEND_CAP_USD:
        return MAX_SPEND_CAP_USD
    return value


def resolve_coingecko_plan(api_key: str, raw_plan: str | None) -> str:
    """A present key uses the Pro API. An explicit demo plan keeps the demo host.

    No key means the public GeckoTerminal host, even if a plan name is set.
    """
    if not (api_key or "").strip():
        return "public"
    plan = (raw_plan or "").strip().lower()
    if plan == "demo":
        return "demo"
    return "pro"


def load_settings() -> Settings:
    api_key = (os.environ.get("COINGECKO_API_KEY") or "").strip()
    plan = resolve_coingecko_plan(api_key, os.environ.get("COINGECKO_PLAN"))
    try:
        max_tokens = int(os.environ.get("XAVA_MAX_COMPLETION_TOKENS") or DEFAULT_MAX_COMPLETION_TOKENS)
    except ValueError:
        max_tokens = DEFAULT_MAX_COMPLETION_TOKENS
    max_tokens = max(1, min(max_tokens, 16384))
    return Settings(
        coingecko_api_key=api_key,
        coingecko_plan=plan,
        solana_rpc_url=(os.environ.get("SOLANA_RPC_URL") or DEFAULT_SOLANA_RPC).strip(),
        xava_api_key=(os.environ.get("XAVA_API_KEY") or "").strip(),
        xava_base_url=(os.environ.get("XAVA_BASE_URL") or DEFAULT_XAVA_BASE_URL).strip().rstrip("/"),
        xava_model=(os.environ.get("XAVA_MODEL") or DEFAULT_MODEL).strip(),
        xava_max_completion_tokens=max_tokens,
        xava_spend_cap_usd=_cap(os.environ.get("XAVA_SPEND_CAP_USD")),
        gates=Gates(),
    )
