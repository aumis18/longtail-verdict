# Hit / miss scoreboard — 2026-12-05T12:00:00Z

This scoreboard is a small sample. It is not a trading record and it is not evidence of an edge. READY_FOR_REVIEW is not a recommendation to trade.

Logged verdicts: 6. Not due yet: 1. Unique later readings: 5.

Scored readings: 4. Hits: 2. Misses: 2. Unscored readings: 1.

A hit is a BLOCK whose price or reserve later collapsed, or a READY_FOR_REVIEW whose price and reserve both held. A miss is the opposite. Mixed moves and missing later quotes are not scored. Collapse means price or reserve fell to 20 percent or less of the logged value. Held means both stayed at 50 percent or more. One later quote can fill every horizon that is already due; those horizons share a reading and the headline counts that reading once.

| Horizon | Hit | Miss | Unscored | Not filled |
| --- | --- | --- | --- | --- |
| h24 | 2 | 2 | 1 | 0 |
| h72 | 2 | 1 | 1 | 0 |

## Verdicts

- DROP BLOCK at 2026-12-02T00:00:00Z price 1.00 reserve 10000
  - h24: outcome collapse, score hit, later price 0.10, later reserve 1000, age hours 84.00
  - h72: outcome collapse, score hit, later price 0.10, later reserve 1000, age hours 84.00

- STAY BLOCK at 2026-12-02T00:00:00Z price 1.00 reserve 10000
  - h24: outcome held, score miss, later price 0.90, later reserve 9000, age hours 84.00
  - h72: outcome held, score miss, later price 0.90, later reserve 9000, age hours 84.00

- STEADY READY_FOR_REVIEW at 2026-12-02T00:00:00Z price 1.00 reserve 10000
  - h24: outcome held, score hit, later price 0.95, later reserve 11000, age hours 84.00
  - h72: outcome held, score hit, later price 0.95, later reserve 11000, age hours 84.00

- FADE READY_FOR_REVIEW at 2026-12-04T00:00:00Z price 1.00 reserve 8000
  - h24: outcome collapse, score miss, later price 0.05, later reserve 500, age hours 36.00

- FRESH READY_FOR_REVIEW at 2026-12-05T10:00:00Z price 1.00 reserve 9000
  - no later reading

- GONE BLOCK at 2026-12-02T00:00:00Z price 1.00 reserve 7000
  - h24: outcome unknown, score unscored, later price unknown, later reserve unknown, age hours 84.00
  - h72: outcome unknown, score unscored, later price unknown, later reserve unknown, age hours 84.00

Data by CoinGecko — https://www.coingecko.com/
