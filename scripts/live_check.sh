#!/usr/bin/env bash
# Probe CoinGecko, Solana RPC, DexScreener, and rugcheck, then one live scan.
# Prints status codes, latency, and row counts. Does not print keys or headers.
# Requires COINGECKO_API_KEY for the Pro API and XAVA_API_KEY for a model memo.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -f .venv/bin/activate ]]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi
exec python3 -m longtail_verdict live-check "$@"
