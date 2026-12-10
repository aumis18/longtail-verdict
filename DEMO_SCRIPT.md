# Demo script (about 3 minutes)

Two live commands, then stop. Do not say buy, sell, or ape. Do not promise that a pool will pass. The checklist is the same for a new pool and for an old token.

Have the terminal full width. `COINGECKO_API_KEY` and `XAVA_API_KEY` should be set. Each memo is about $0.0006. The checklist does not change, and the verdict is never BUY.

**0:00–0:20.** "Long Tail Verdict is read-only. CoinGecko lists the pool. Solana RPC reads the mint. The only verdicts are READY_FOR_REVIEW and BLOCK. There is no wallet and no trade."

**0:20–1:20.** Run a short live scan. The Xava memo is the one to show. Each pool prints a line while it is checked:

```bash
python3 -m longtail_verdict scan --limit 5 --out /tmp/longtail-live
```

If the model is down, the same scan with the template memo:

```bash
python3 -m longtail_verdict scan --limit 5 --no-llm --out /tmp/longtail-live
```

Point at `candidates_seen` and `candidates_checked`. "Limit 5 means five of the new pools were checked, not that the feed only had five." Open `/tmp/longtail-live/daily.html`. Expect BLOCK. Say why, using the reasons on the page, in this plain language:

- "This mint is Token-2022. Its extensions are not read here, so the verdict is BLOCK."
- Reserve under the 5000 USD line.
- Largest holder share over 20 percent. If the source column says `rugcheck_fallback`, the public RPC refused the holder call and rugcheck supplied the share. The gate is the same.

**1:20–2:40.** Run the same pipeline on one established token that is not a stablecoin. Jupiter (JUP) on Solana is the example. It is not a new pool, and the gates are not loosened. Do not promise READY_FOR_REVIEW:

```bash
python3 -m longtail_verdict analyze JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN --out /tmp/longtail-jup
```

If the model is down:

```bash
python3 -m longtail_verdict analyze JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN --no-llm --out /tmp/longtail-jup
```

Open the brief. Read the verdict line, the CoinGecko price and reserve, the Solana RPC mint and freeze lines, and the Source column. The memo names reason ids. The report lists each reason once. "READY_FOR_REVIEW means every required line passed. BLOCK means one of them did not. Neither one is a trade. A large known holder can still fail the 20 percent line."

**2:40–3:00.** If a memo is on screen, point at "What would change this verdict". "Figures come from facts.display. A long raw float, or a memo that repeats the instruction text, is rejected and retried once." Stop.
