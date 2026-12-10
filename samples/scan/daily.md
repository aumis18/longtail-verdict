# Long Tail Verdict — 2026-12-05T12:00:00Z

Read-only research brief for brand-new Solana pools. The only verdicts are READY_FOR_REVIEW and BLOCK.

Mode: `fixtures`. CoinGecko access: `fixture`. Candidates seen: 3. Candidates checked: 3. Limit: 10.

READY_FOR_REVIEW: 1. BLOCK: 2.

READY_FOR_REVIEW means the checklist passed. It is not a statement that a pool is safe, and it is not a trade instruction.

Data by CoinGecko — https://www.coingecko.com/

## NORTH — READY_FOR_REVIEW

- Name: Northstar
- Pool: `NorthPool11111111111111111111111111111111`
- Mint: `NorthMint11111111111111111111111111111111`
- DEX: raydium
- Created: 2026-12-05T03:16:46Z
- Dossier: `1679d580fd267e134ccf933df78f185634d48b14c521426a8f9c46375f70c53e`
- Memo source: `template`
- Grounding: `pass`
- Holder source: Solana RPC

Verdict: READY_FOR_REVIEW

Sources: price/reserve: CoinGecko; mint: Solana RPC; holders: Solana RPC.

NORTH (Northstar) is Solana pool NorthPool11111111111111111111111111111111.
CoinGecko price is 0.00250 USD and CoinGecko reserve is 18420.55 USD.
Mint authority is revoked. Freeze authority is revoked.
Largest holder share is 8.40 percent.

Report reasons: none
Warning: rugcheck warning: Large Amount of LP Unlocked.

What would change this verdict
- A failed checklist line, or a required fact becoming unknown, would change this verdict.

Checklist lines that passed:

- on-chain mint authority is revoked
- on-chain freeze authority is revoked
- CoinGecko reserve 18420.55 USD meets the minimum 5000 USD
- CoinGecko price 0.00250 USD is on the dossier
- on-chain top holder share 8.40 percent is within the maximum 20 percent
- on-chain top ten holder share 31.20 percent is within the maximum 50 percent

Warnings:

- rugcheck warning: Large Amount of LP Unlocked

### CoinGecko compared with the chain

No compared CoinGecko and on-chain values differ. Incomplete fields stay unknown.

| Field | Status | CoinGecko | Source | Value |
| --- | --- | --- | --- | --- |
| decimals | agree | 6 | Solana RPC | 6 |
| supply | agree (relative tolerance 0.01) | 1.00B | Solana RPC | 1.00B |
| mint authority | agree | revoked | Solana RPC | revoked |
| freeze authority | agree | revoked | Solana RPC | revoked |
| top holder share | incomplete | unknown | Solana RPC | 8.40 |

### Listing cross-check

CoinGecko price 0.00250, DexScreener price 0.00248, relative gap 0.008, status within_band.

Evidence:

- `ev-cg-discovery` coingecko new_pool: ok
- `ev-cg-pool` coingecko pool: ok
- `ev-cg-token` coingecko token: ok
- `ev-cg-info` coingecko token_info: ok
- `ev-cg-holders` coingecko top_holders: not ok (not requested: top holders are an Analyst-plan endpoint and this run uses the demo plan)
- `ev-rpc-mint` solana_rpc mint_account: ok
- `ev-rpc-holders` solana_rpc largest_accounts: ok
- `ev-dex-pair` dexscreener pair: ok
- `ev-rugcheck` rugcheck report: ok

## MINTY — BLOCK

- Name: Mintkey
- Pool: `MintkeyPool111111111111111111111111111111`
- Mint: `MintkeyMint111111111111111111111111111111`
- DEX: pump-fun
- Created: 2026-12-05T03:16:46Z
- Dossier: `07bec1c2f08d61cb61acc4a84a31950030c5a57f82744f696ffbefa245c5a2b6`
- Memo source: `template`
- Grounding: `pass`
- Holder source: Solana RPC

Verdict: BLOCK

Sources: price/reserve: CoinGecko; mint: Solana RPC; holders: Solana RPC.

MINTY (Mintkey) is Solana pool MintkeyPool111111111111111111111111111111.
CoinGecko price is 0.000800 USD and CoinGecko reserve is 932.54 USD.
Mint authority is active. Freeze authority is revoked.
Largest holder share is 44.00 percent.

Report reasons: mint-authority, reserve, top-holder

What would change this verdict
- mint authority revoked
- reserve reaches $5,000
- top holder share below 20%

Reasons:

- `mint-authority` on-chain mint authority is active
- `reserve` CoinGecko reserve 932.54 USD is below the minimum 5000 USD
- `top-holder` on-chain top holder share 44.00 percent is above the maximum 20 percent

Warnings:

- rugcheck is unknown (rugcheck_not_fetched)

### CoinGecko compared with the chain

No compared CoinGecko and on-chain values differ. Incomplete fields stay unknown.

| Field | Status | CoinGecko | Source | Value |
| --- | --- | --- | --- | --- |
| decimals | agree | 6 | Solana RPC | 6 |
| supply | agree (relative tolerance 0.01) | 1.00B | Solana RPC | 1.00B |
| mint authority | agree | active | Solana RPC | active |
| freeze authority | agree | revoked | Solana RPC | revoked |
| top holder share | incomplete | unknown | Solana RPC | 44.00 |

### Listing cross-check

CoinGecko price 0.000800, DexScreener price unknown, relative gap unknown, status incomplete.

Evidence:

- `ev-cg-discovery` coingecko new_pool: ok
- `ev-cg-pool` coingecko pool: ok
- `ev-cg-token` coingecko token: ok
- `ev-cg-info` coingecko token_info: ok
- `ev-cg-holders` coingecko top_holders: not ok (not requested: top holders are an Analyst-plan endpoint and this run uses the demo plan)
- `ev-rpc-mint` solana_rpc mint_account: ok
- `ev-rpc-holders` solana_rpc largest_accounts: ok
- `ev-dex-pair` dexscreener pair: not ok (dexscreener_not_fetched)
- `ev-rugcheck` rugcheck report: not ok (rugcheck_not_fetched)

## SPLIT — BLOCK

- Name: Splitfig
- Pool: `SplitPool11111111111111111111111111111111`
- Mint: `SplitMint11111111111111111111111111111111`
- DEX: meteora
- Created: 2026-12-05T03:16:46Z
- Dossier: `8ee0120798456b37755455b5a17ac9a459c6dafc64474a6361aba4d723485c2c`
- Memo source: `template`
- Grounding: `pass`
- Holder source: Solana RPC

Verdict: BLOCK

Sources: price/reserve: CoinGecko; mint: Solana RPC; holders: Solana RPC.

SPLIT (Splitfig) is Solana pool SplitPool11111111111111111111111111111111.
CoinGecko price is 0.0100 USD and CoinGecko reserve is 22000.00 USD.
Mint authority is revoked. Freeze authority is active.
Largest holder share is 12.00 percent.

Report reasons: freeze-authority, decimals, supply, disagreement, disagreement-2, price

What would change this verdict
- freeze authority revoked
- CoinGecko decimals and the on-chain decimals agree
- CoinGecko supply and the on-chain supply agree
- CoinGecko freeze authority and the on-chain freeze authority agree
- CoinGecko top holder share and the on-chain top holder share agree
- CoinGecko and DexScreener prices inside the listing band

Reasons:

- `freeze-authority` on-chain freeze authority is active
- `decimals` CoinGecko decimals 9 differs from on-chain decimals 6
- `supply` CoinGecko supply 500.00B differs from on-chain supply 0.500B
- `disagreement` CoinGecko freeze authority revoked differs from on-chain freeze authority active
- `disagreement-2` CoinGecko top holder share 40.00 differs from on-chain top holder share 12.00
- `price` CoinGecko price 0.0100 and DexScreener price 0.00400 differ by relative gap 0.600 which is above 0.250

### CoinGecko compared with the chain

Disagreement: at least one compared field does not match.

| Field | Status | CoinGecko | Source | Value |
| --- | --- | --- | --- | --- |
| decimals | differ | 9 | Solana RPC | 6 |
| supply | differ (relative tolerance 0.01) | 500.00B | Solana RPC | 0.50B |
| mint authority | agree | revoked | Solana RPC | revoked |
| freeze authority | differ | revoked | Solana RPC | active |
| top holder share | differ | 40.00 | Solana RPC | 12.00 |

### Listing cross-check

CoinGecko price 0.0100, DexScreener price 0.00400, relative gap 0.6, status differ.

Evidence:

- `ev-cg-discovery` coingecko new_pool: ok
- `ev-cg-pool` coingecko pool: ok
- `ev-cg-token` coingecko token: ok
- `ev-cg-info` coingecko token_info: ok
- `ev-cg-holders` coingecko top_holders: ok
- `ev-rpc-mint` solana_rpc mint_account: ok
- `ev-rpc-holders` solana_rpc largest_accounts: ok
- `ev-dex-pair` dexscreener pair: ok
- `ev-rugcheck` rugcheck report: ok

## How to read a disagreement

A row is a disagreement only when CoinGecko and the chain both had a value and those values did not match. A blank side is incomplete, which is unknown, not a match and not a filled-in number.

## Limitations

Holder share includes pool vaults when this desk cannot name them. Token-2022 extensions are not interpreted, so those mints are blocked. A missing required fact is blocked rather than guessed.

Data by CoinGecko — https://www.coingecko.com/
