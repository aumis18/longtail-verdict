# Long Tail Verdict

Read-only research for brand-new Solana pools. The desk pulls a pool from CoinGecko's onchain API, checks the mint and the largest holders on a public Solana RPC, freezes both into a hash-stamped dossier, and lets a checklist say only one of two things: `READY_FOR_REVIEW` or `BLOCK`. A short memo is written from that dossier. If the memo contains a number the dossier does not contain, or trade wording, the memo is rejected.

This is an entry for the Superteam Earn × CoinGecko Long Tail hackathon, AI Agents track. The build window ends 15 December 2026, 4:59 PM MST (23:59 UTC). It does not hold a wallet, a private key, or a signing path, and it does not send transactions.

The committed sample is the fixture run, not a live call:

- [Daily brief](samples/scan/daily.html) (markdown: [samples/scan/daily.md](samples/scan/daily.md))
- [Scoreboard](samples/scoreboard/scoreboard.html)

Data by CoinGecko — https://www.coingecko.com/

## What a run does

1. Read new Solana pools from CoinGecko onchain (`/onchain/networks/solana/new_pools`), which is the GeckoTerminal new-pool feed.
2. For each pool, read the token, the token info, and the pool from CoinGecko. Price, reserve, and 24 hour volume come from the pool. Decimals, supply, mint authority, and freeze authority come from the token and token-info payloads. Top holders are requested when the key is on the Pro API (Analyst, Lite, and Pro). A demo key, or no key, leaves that evidence as not requested.
3. Read the mint account and the largest token accounts from Solana JSON-RPC. Optionally read a public rugcheck report and a DexScreener pair. A failed read stays unknown.
4. Freeze the facts and the evidence ids into a canonical JSON dossier and stamp it with SHA-256.
5. Compare CoinGecko with the chain. A difference is shown. It is also a reason to block.
6. The checklist returns `READY_FOR_REVIEW` or `BLOCK`. Missing required facts block. Nothing is filled in to make a gate pass.
7. Write a plain-English memo from the frozen dossier. `--no-llm` uses a template that only quotes dossier fields. With a key, an OpenAI-compatible chat call writes the memo, and the grounding check can throw that text away.
8. Append the verdict to a jsonl log. Later, `scoreboard --recheck` reads price and reserve again and scores the old verdict. The scoreboard always says the sample is small.

`READY_FOR_REVIEW` means the checklist passed. It is not a claim that the pool is safe, and it is not a trade instruction.

## Architecture

```mermaid
flowchart TD
  scan[scan] --> cg[CoinGecko onchain provider]
  cg --> scout[paperdesk scout]
  scout --> rpc[Solana RPC read]
  rpc --> risk[paperdesk risk]
  cg --> dossier[hash-stamped dossier]
  risk --> dossier
  dossier --> compare[disagreement panel]
  compare --> judge[checklist judge]
  judge --> memo[memo writer]
  memo --> ground[grounding validator]
  ground --> brief[markdown and HTML brief]
  judge --> log[verdict log]
  log --> board[24h and 72h scoreboard]
```

## Reused and new

The build request pointed at an attached `paperdesk_src.tar.gz`, an earlier watch-only Solana paper desk. That archive was not on disk, and it is not in the public history of the owner's Xava paper desk. The four modules under `vendor/paperdesk/` were rewritten on 5 December 2026 to the contract that desk was described with. They were not copied byte for byte. See [vendor/paperdesk/PROVENANCE.md](vendor/paperdesk/PROVENANCE.md).

| Piece | Where | Status |
| --- | --- | --- |
| Scout for GeckoTerminal-shaped pools and DexScreener pairs | `vendor/paperdesk/scout.py` | Rewritten watch-only core |
| SPL mint codec, largest-holder math, rugcheck summary | `vendor/paperdesk/risk.py` | Rewritten watch-only core |
| Canonical dossier and SHA-256 stamp | `vendor/paperdesk/dossier.py` | Rewritten watch-only core |
| Checklist judge | `vendor/paperdesk/judge.py` | Rewritten watch-only core |
| CoinGecko provider, demo and pro headers | `longtail_verdict/coingecko.py` | New, after 1 Dec 2026 |
| Disagreement panel | `longtail_verdict/disagreement.py` | New |
| Memo writer | `longtail_verdict/memo.py`, `llm.py` | New |
| Grounding validator | `longtail_verdict/grounding.py` | New |
| Hit/miss scoreboard | `longtail_verdict/scoreboard.py` | New |
| Daily markdown and HTML | `longtail_verdict/report.py` | New |

The Bitcoin up/down desk and the longshot module were not imported. The memo client follows the same shape as that desk's Xava client: OpenAI-compatible `POST /chat/completions`, `max_completion_tokens`, no temperature, a local spend ledger, and a template when the key is missing. The code here is a new file, not a copy of the Bitcoin module.

Hackathon rule this is aimed at: an existing project may enter only with a feature built from 1 December 2026. The provider, disagreement panel, memo, grounding check, scoreboard, and brief are that new work. The watch-only core was rewritten in this repo on 5 December 2026 because the old archive was not available to vendor.

## Setup

Python 3.11 or newer. No extra runtime packages.

```bash
bash scripts/setup.sh
source .venv/bin/activate
cp .env.example .env
```

Put keys in the environment of the machine that runs live checks, or in an untracked `.env` that you do not commit. The names are below. This README has no key values. `bash scripts/key_scan.sh` checks the tree and git history and prints only file names.

| Variable | Role |
| --- | --- |
| `COINGECKO_API_KEY` | When set, requests use `https://pro-api.coingecko.com/api/v3` and the header `x-cg-pro-api-key`. Empty falls back to the public GeckoTerminal host. |
| `COINGECKO_PLAN` | Leave unset for the Pro API. Set to `demo` only when the key is a Demo key (`x-cg-demo-api-key` on `https://api.coingecko.com/api/v3`). |
| `SOLANA_RPC_URL` | Read-only JSON-RPC. Default `https://api.mainnet-beta.solana.com`. |
| `XAVA_API_KEY` | Memo model. Empty, or `--no-llm`, uses the template. |
| `XAVA_BASE_URL` | Default `https://xavainf.com/v1`. |
| `XAVA_MODEL` | Default `openai/gpt-5-nano`. |
| `XAVA_MAX_COMPLETION_TOKENS` | Default `4096`. That model spends part of the budget on reasoning before it writes the memo. The request field is `max_completion_tokens`. Temperature is omitted. |
| `XAVA_SPEND_CAP_USD` | Default `1`. The code refuses a cap above `5`. |
| `XAVA_SPEND_PATH` | Default `.xava_spend.json`. The key is not written there. |

CoinGecko supplies the new-pool list, the pool's price, reserve, and volume, the token's decimals and supply, and, on the Pro API, top holders and `/ping`. Solana RPC supplies mint authority, freeze authority, and holder share. The checklist does not invent a missing figure. A 401 or 403 on top holders is stored as unavailable.

Paper only. This desk is watch-only. It has no wallet, no private key, and no signing path. The only verdicts are `READY_FOR_REVIEW` and `BLOCK`. It never says buy or sell, and it never sends a trade.

## How to run

Offline, no keys, which is what the tests and the committed sample use:

```bash
python3 -m longtail_verdict scan --fixtures --no-llm --limit 10 --out samples/scan --now 2026-12-05T12:00:00Z
python3 -m longtail_verdict scoreboard --fixtures --recheck --out samples/scoreboard --now 2026-12-05T12:00:00Z
python3 -m pytest
```

Live, with the memo model, after `XAVA_API_KEY` is set. A memo on `openai/gpt-5-nano` is about $0.0006. The printout says how many new-pool candidates were seen and how many were checked, and one line per pool while it runs. The demo uses Jupiter (`JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN`), not a stablecoin. The gates do not change, and the verdict is never BUY:

```bash
python3 -m longtail_verdict scan --limit 5 --out out
python3 -m longtail_verdict analyze JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN --out out
```

Same commands with the template memo, if the model is down:

```bash
python3 -m longtail_verdict scan --limit 5 --no-llm --out out
python3 -m longtail_verdict analyze JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN --no-llm --out out
```

Score a log after time has passed. This rewrites the log with the later quotes filled in:

```bash
python3 -m longtail_verdict scoreboard --recheck --log out/verdicts.jsonl --out out
```

On the machine where `COINGECKO_API_KEY` and `XAVA_API_KEY` are set, one live pass probes `/ping` and every endpoint the scan and the scoreboard use, then runs one scan, the grounding check, and the scoreboard. It prints status codes, latency, and row counts. It does not print the key or request headers. Output lands in `runs/live/<timestamp>/`, which is gitignored:

```bash
bash scripts/live_check.sh
```

The same command is `python3 -m longtail_verdict live-check`. Add `--no-llm` to skip the memo model. Default scan limit is 1.

`scan` writes `daily.md`, `daily.html`, `dossiers/*.json`, and appends `verdicts.jsonl`. `scoreboard` writes `scoreboard.md` and `scoreboard.html`.

After `pip install -e .` the same commands are `longtail-verdict scan --limit 10` and `longtail-verdict scoreboard`.

## Verdicts

The judge in `vendor/paperdesk/judge.py` blocks when any required fact is missing or fails. The pipeline then adds a block for every CoinGecko versus chain disagreement, for a DexScreener price gap above the line, and for a rugcheck authority that contradicts the chain. If any reason exists, the verdict is `BLOCK` and the passing lines are cleared so they are not read as a clean bill.

Default gates, frozen into the dossier before the decision:

| Gate | Default |
| --- | --- |
| Minimum CoinGecko reserve | 5000 USD |
| Maximum top holder share | 20 percent |
| Maximum top ten holder share | 50 percent |
| Supply relative tolerance | 0.01 |
| Holder-share tolerance | 2 percentage points |
| DexScreener price gap that blocks | 0.25 relative |

Also required for `READY_FOR_REVIEW`:

- A pool address and a mint.
- An initialized SPL token mint. Token-2022 accounts are blocked because the extensions are not interpreted. Any other program is blocked.
- Mint authority revoked and freeze authority revoked. Unknown is a block, not a pass.
- On-chain supply and both holder shares known.
- CoinGecko price and reserve known.
- Rugcheck, if the report was fetched: not rugged, no danger flag other than unlocked LP, no insider network. A missing rugcheck is a warning, not a pass and not by itself a block. Unlocked LP is recorded as a warning because it describes the pool structure, and the warning is still printed.
- No disagreement on decimals, UI supply, mint authority, freeze authority, or top holder share.
- If both CoinGecko and DexScreener have a price, the relative gap is at most 0.25. A missing DexScreener price stays incomplete.

Holder share includes pool vaults. This desk does not try to guess which account is the vault. A vault above the line blocks review, and the reason says it is the holder share, not a named whale.

The fixture bundle has three pools: Northstar passes, Mintkey is blocked for an active mint authority, thin reserve, and a 44 percent holder, and Splitfig is blocked because CoinGecko and the chain disagree and the two listing prices diverge.

## Grounding

The dossier includes `facts.display` figures (USD to two decimals, or three significant figures under 1 USD, and percents to two decimals). The memo is told to copy those strings and not the long raw floats. The published shape is a one-line verdict, two to four sentences, bullet reasons, and "What would change this verdict". A shown number is accepted when it equals a dossier value rounded or truncated to the digits on the page. A float with more than eight significant digits, or text that echoes the instruction "(READY_FOR_REVIEW or BLOCK)", is rejected and retried once. A different value is still rejected. Tokens such as `h24`, `24h`, and `72 hours` are time windows, not figures. The problems and a short excerpt of the rejected text are stored on the verdict.

Transient network errors (SSL unexpected EOF, connection reset, timeouts, and HTTP 5xx) are retried twice in the shared HTTP client. A `/ping` that succeeds on a retry is a pass. The probe line includes `retries=`.

Rejection does not invent a replacement figure. The published memo becomes the template, which is built only by quoting dossier fields, and the rejected text is kept on the case as `rejected_text`. If the template itself failed the check, the published line is "Memo withheld."

`--no-llm` never calls the model. With a key, a spend-cap refusal, an HTTP error, or an empty completion also falls back to the template. The default cap is 1 USD and cannot be set above 5 USD. At the list price used for `openai/gpt-5-nano` (0.05 USD / 1M input, 0.40 USD / 1M output), a 4096-token completion budget is on the order of a fraction of a cent per memo before reasoning tokens, plus the actual reasoning the model spends inside that budget.

## Disagreement

The panel compares decimals, UI supply, mint authority, freeze authority, and top holder share. A side that was not fetched is `incomplete`, which means unknown. It is not treated as a match, and it is not given a made-up value. `differ` is a block. The daily brief has a section for this comparison, and a separate listing cross-check for CoinGecko versus DexScreener. The listing cross-check is not described as an on-chain fact.

## Scoreboard

Each logged verdict stores the CoinGecko price and reserve at decision time. `scoreboard --recheck` fills a horizon once the verdict is at least 24 hours old, and the 72 hour horizon once it is at least 72 hours old. The later quote is the price at the time of the recheck, not a candle from the exact hour. If one recheck fills both due horizons, they share a reading id and the headline counts that reading once.

| Later move | Meaning |
| --- | --- |
| Collapse | Price or reserve fell to 20 percent or less of the logged value |
| Held | Both price and reserve stayed at 50 percent or more |
| Mixed or unknown | Not scored |

A hit is a `BLOCK` that later collapsed, or a `READY_FOR_REVIEW` that later held. A miss is the opposite. The fixture scoreboard is 2 hits, 2 misses, 1 unscored reading, and 1 verdict that is not due yet. That is a toy sample with known inputs. It is not evidence of an edge.

## Tests

`python3 -m pytest` uses the recorded files in `longtail_verdict/fixtures/` and does not open a socket. `bundle.json` is a CoinGecko-shaped new-pool document plus token, info, pool, holder, DexScreener, rugcheck, and Solana RPC bodies. The mint accounts are real 82-byte SPL prefixes, base64-encoded, and the tests parse them. `scoreboard_log.jsonl` and `recheck.json` are the later-reading sample.

Regenerate the JSON after a codec change with:

```bash
python3 -m longtail_verdict.fixtures.build_bundle
```

## Limitations

- Holder concentration counts pool vaults. Many new pools will block on that line even when the large account is the pool.
- Token-2022 transfer fees, permanent delegates, and mint close authorities are not decoded. Those mints are blocked.
- A run without a CoinGecko key, or with `COINGECKO_PLAN=demo`, does not call top holders. The chain's largest accounts are the holder fact. If that RPC fails, the holder share is unknown and the verdict is `BLOCK`.
- Rugcheck is a best-effort public read. When it is down, cluster status is unknown.
- DexScreener is a second listing, not a chain read.
- The public Solana RPC often refuses `getTokenLargestAccounts`. When that call fails, holder share falls back to rugcheck `topHolders` and is labeled `holder_source=rugcheck_fallback`. If both fail, the share stays unknown and the verdict is `BLOCK`. A rate-limit on holders does not erase the mint-authority evidence. Set `SOLANA_RPC_URL` to a provider that allows the method when you have one.
- Every HTTP call sends `User-Agent: longtail-verdict/0.1`. A memo-host rejection is stored as a status and a short message, and the template memo is what gets published.
- The scoreboard is not a trading record. Four scored fixture readings are not a result.
- The model can still write a fluent memo that is wrong in words rather than numbers. Grounding catches numbers and a list of trade words. It does not catch a false adjective that contains no digit.
- No wallet, no keypair, no `sendTransaction`.

## Demo

The 2–3 minute recording script is [DEMO_SCRIPT.md](DEMO_SCRIPT.md). It uses the fixture scan so the video does not depend on a rate limit. Draft progress posts, not posted, are in [drafts/x_posts.md](drafts/x_posts.md).

## Private repo

Keep this repository private. Do not commit API keys. `bash scripts/key_scan.sh` checks the work tree and git history. Live output under `runs/live/` stays untracked. The sample briefs in `samples/` are fixture output.
