"""OpenAI-compatible memo client.

Calls stay off unless XAVA_API_KEY is set. gpt-5-nano is sent
max_completion_tokens and no temperature, because that model rejects a
custom temperature and spends part of the completion budget on reasoning.
A missing key, a spend-cap refusal, or a transport error returns the
template instead of a guessed memo.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

import urllib.error
import urllib.request

from longtail_verdict.config import DEFAULT_MODEL, Settings
from longtail_verdict.httputil import USER_AGENT, apply_user_agent, loads, short_http_message

# List prices for openai/gpt-5-nano, USD per 1M tokens, as used by the
# owner's earlier Xava paper desk (catalog checked 23 November 2026).
INPUT_USD_PER_1M = Decimal("0.05")
OUTPUT_USD_PER_1M = Decimal("0.40")
CHARS_PER_TOKEN = 3


@dataclass
class LLMResult:
    text: str
    source: str
    model: Optional[str] = None
    cost_usd: str = "0"
    input_tokens: int = 0
    output_tokens: int = 0
    error: Optional[str] = None


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, math.ceil(len(text) / CHARS_PER_TOKEN))


def estimate_cost_usd(system: str, user: str, max_completion_tokens: int) -> Decimal:
    input_tokens = _estimate_tokens(system) + _estimate_tokens(user) + 64
    output_tokens = max(0, max_completion_tokens)
    return (Decimal(input_tokens) / Decimal(1_000_000)) * INPUT_USD_PER_1M + (
        Decimal(output_tokens) / Decimal(1_000_000)
    ) * OUTPUT_USD_PER_1M


def _ledger_path() -> Path:
    return Path(os.environ.get("XAVA_SPEND_PATH") or ".xava_spend.json")


def _spent(path: Path) -> Decimal:
    if not path.exists():
        return Decimal("0")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Decimal(str(data.get("spent_usd") or "0"))
    except Exception:
        return Decimal("0")


def _record(path: Path, *, cost: Decimal, model: str, purpose: str, input_tokens: int, output_tokens: int) -> None:
    data: dict[str, Any] = {"spent_usd": "0", "calls": []}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {"spent_usd": "0", "calls": []}
    spent = Decimal(str(data.get("spent_usd") or "0")) + cost
    data["spent_usd"] = format(spent, "f")
    calls = list(data.get("calls") or [])
    calls.append(
        {
            "purpose": purpose,
            "model": model,
            "cost_usd": format(cost, "f"),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        }
    )
    data["calls"] = calls
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _read_completion(data: dict[str, Any]) -> tuple[str, Optional[str], int, int]:
    text = _message_text(data).strip()
    finish = None
    try:
        finish = (data.get("choices") or [{}])[0].get("finish_reason")
    except (AttributeError, TypeError):
        finish = None
    usage = data.get("usage") or {}
    in_tok = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    out_tok = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    return text, finish if isinstance(finish, str) else None, in_tok, out_tok


def _message_text(payload: dict[str, Any]) -> str:
    try:
        message = payload["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        return ""
    content = (message or {}).get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or ""))
        return "".join(parts)
    return ""


class MemoClient:
    def __init__(self, settings: Settings, opener: Any = None) -> None:
        self.settings = settings
        self.opener = opener

    def complete(self, *, system: str, user: str, fallback: str, purpose: str) -> LLMResult:
        if not self.settings.xava_api_key:
            return LLMResult(text=fallback, source="template")
        max_out = self.settings.xava_max_completion_tokens
        estimate = estimate_cost_usd(system, user, max_out)
        path = _ledger_path()
        spent = _spent(path)
        if spent + estimate > self.settings.xava_spend_cap_usd:
            return LLMResult(
                text=fallback,
                source="template_spend_cap",
                model=self.settings.xava_model,
                error="spend_cap_would_be_exceeded",
            )
        url = f"{self.settings.xava_base_url}/chat/completions"
        data, error = self._post(url, system, user, max_out, reasoning=True)
        if error and "reasoning_effort" in error and error.startswith("http_400"):
            data, error = self._post(url, system, user, max_out, reasoning=False)
        if error or not isinstance(data, dict):
            return LLMResult(text=fallback, source="template_error", model=self.settings.xava_model, error=error or "empty_response")
        text, finish, in_tok, out_tok = _read_completion(data)
        if not text and finish == "length":
            data, error = self._post(url, system, user, max_out, reasoning=True)
            if error and "reasoning_effort" in error and error.startswith("http_400"):
                data, error = self._post(url, system, user, max_out, reasoning=False)
            if isinstance(data, dict) and not error:
                text, finish, in_tok, out_tok = _read_completion(data)
            if not text:
                return LLMResult(
                    text=fallback,
                    source="template_error",
                    model=self.settings.xava_model,
                    error=f"empty_model_content finish={finish or 'length'}",
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                )
        elif not text:
            return LLMResult(
                text=fallback,
                source="template_error",
                model=self.settings.xava_model,
                error=f"empty_model_content finish={finish or 'unknown'}",
                input_tokens=in_tok,
                output_tokens=out_tok,
            )
        cost = (Decimal(in_tok) / Decimal(1_000_000)) * INPUT_USD_PER_1M + (
            Decimal(out_tok) / Decimal(1_000_000)
        ) * OUTPUT_USD_PER_1M
        _record(path, cost=cost, model=self.settings.xava_model, purpose=purpose, input_tokens=in_tok, output_tokens=out_tok)
        return LLMResult(
            text=text,
            source="xava",
            model=self.settings.xava_model,
            cost_usd=format(cost, "f"),
            input_tokens=in_tok,
            output_tokens=out_tok,
        )

    def _post(self, url: str, system: str, user: str, max_out: int, *, reasoning: bool) -> tuple[Any, Optional[str]]:
        payload: dict[str, Any] = {
            "model": self.settings.xava_model or DEFAULT_MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_completion_tokens": max_out,
        }
        if reasoning:
            payload["reasoning_effort"] = "low"
        body = json.dumps(payload).encode("utf-8")
        request_headers = {
            "Authorization": f"Bearer {self.settings.xava_api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        try:
            if self.opener is not None:
                raw = self.opener(url, body, request_headers)
            else:
                req = urllib.request.Request(url, data=body, headers=request_headers, method="POST")
                apply_user_agent(req)
                with urllib.request.urlopen(req, timeout=45) as response:
                    raw = response.read()
            return loads(raw), None
        except urllib.error.HTTPError as exc:
            try:
                raw_body = exc.read()
            except Exception:
                raw_body = b""
            return None, short_http_message(exc.code, raw_body, self.settings.xava_api_key)
        except Exception as exc:  # noqa: BLE001
            return None, str(exc).replace(self.settings.xava_api_key, "[REDACTED]")[:300]
