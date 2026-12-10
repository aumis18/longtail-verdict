# Vendored paper desk

This folder is the watch-only core that `longtail-verdict` sits on:

- `scout.py` turns a GeckoTerminal-style new-pool payload, or a DexScreener pair payload, into a list of pool hits. It does not score them.
- `risk.py` reads Solana mint accounts and largest-holder RPC responses, plus a public rugcheck report when one was fetched. It does not sign anything.
- `dossier.py` freezes facts and evidence into a canonical JSON document and stamps it with SHA-256.
- `judge.py` applies a checklist. The only verdicts it can return are `READY_FOR_REVIEW` and `BLOCK`.

The build request named an attached `paperdesk_src.tar.gz` from an earlier watch-only Solana paper desk. That archive was not on disk when this repository was created, and it is not in the owner's public GitHub history either. These four modules were therefore rewritten on 5 December 2026 to the contract described for that desk, not copied byte for byte.

Nothing in this folder comes from the Bitcoin up/down desk or the longshot module. Those were left out on purpose.

New work for the Long Tail entry lives outside this folder: the CoinGecko provider, the disagreement panel, the memo writer, the grounding validator, the hit/miss scoreboard, and the daily brief.
