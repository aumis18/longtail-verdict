"""CoinGecko onchain client.

When `COINGECKO_API_KEY` is set, requests go to
https://pro-api.coingecko.com/api/v3 with the header `x-cg-pro-api-key`.
That is the Analyst, Lite, and Pro host. Set `COINGECKO_PLAN=demo` only
when the key is a Demo key (`x-cg-demo-api-key` on api.coingecko.com).

With no key, the public GeckoTerminal host is used and labeled as such.
Top holders are requested only on the pro plan.
"""

from __future__ import annotations

from typing import Any, Callable, Optional
from urllib.parse import urlencode

from longtail_verdict.config import Settings

Transport = Callable[[str, str, Optional[dict[str, str]], Optional[dict[str, Any]]], tuple[int, Any, Optional[str]]]


def _join(base: str, path: str, query: Optional[dict[str, str]] = None) -> str:
    url = base.rstrip("/") + "/" + path.lstrip("/")
    if query:
        url += "?" + urlencode(query)
    return url


class CoinGeckoClient:
    def __init__(self, settings: Settings, transport: Transport) -> None:
        self.settings = settings
        self.transport = transport

    def _headers(self) -> dict[str, str]:
        if not self.settings.coingecko_api_key:
            return {}
        return {self.settings.coingecko_header_name: self.settings.coingecko_api_key}

    def _onchain(self, suffix: str) -> str:
        if self.settings.coingecko_mode == "geckoterminal_public":
            return suffix
        return f"onchain/{suffix}"

    def _get(self, path: str, query: Optional[dict[str, str]] = None) -> tuple[int, Any, Optional[str]]:
        url = _join(self.settings.coingecko_base_url, path, query)
        return self.transport(url, "GET", self._headers(), None)

    def ping(self) -> tuple[int, Any, Optional[str]]:
        if self.settings.coingecko_mode == "geckoterminal_public":
            return 0, {"unavailable": True, "reason": "ping needs a CoinGecko key"}, None
        return self._get("ping")

    def new_pools(self, *, network: str = "solana", page: int = 1) -> tuple[int, Any, Optional[str]]:
        return self._get(
            self._onchain(f"networks/{network}/new_pools"),
            {"include": "base_token,quote_token,dex", "page": str(page)},
        )

    def token(self, mint: str, *, network: str = "solana", include: Optional[str] = None) -> tuple[int, Any, Optional[str]]:
        query = {"include": include} if include else None
        return self._get(self._onchain(f"networks/{network}/tokens/{mint}"), query)

    def token_info(self, mint: str, *, network: str = "solana") -> tuple[int, Any, Optional[str]]:
        return self._get(self._onchain(f"networks/{network}/tokens/{mint}/info"))

    def pool(self, address: str, *, network: str = "solana") -> tuple[int, Any, Optional[str]]:
        return self._get(
            self._onchain(f"networks/{network}/pools/{address}"),
            {"include": "base_token,quote_token,dex"},
        )

    def top_holders(self, mint: str, *, network: str = "solana") -> tuple[int, Any, Optional[str]]:
        if self.settings.coingecko_plan != "pro" or not self.settings.coingecko_api_key:
            return 0, {"unavailable": True, "reason": self.holders_skip_reason()}, None
        path = f"onchain/networks/{network}/tokens/{mint}/top_holders"
        return self._get(path, {"holders": "10"})

    def holders_skip_reason(self) -> str:
        if not self.settings.coingecko_api_key or self.settings.coingecko_plan == "public":
            return "not requested: top holders need a CoinGecko key on the pro plan"
        if self.settings.coingecko_plan != "pro":
            return "not requested: top holders are an Analyst-plan endpoint and this run uses the demo plan"
        return "not requested"
