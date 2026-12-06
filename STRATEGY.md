# STRATEGY.md

The bot is a selective single-asset momentum follower with an equity-curve drawdown gate. It is
fully deterministic and runs in exact integer arithmetic; its two runs agree line for line.

## Decisions

The bot reconstructs its own ledger from the rules: it starts with 1e12 pBTC, and replays each of
its own orders' fills (an order decided at t fills at the asset's next line when that line's t is
exactly t + 15 minutes, at that line's open, with the rules' floor arithmetic and the 0.3% fee).
From that ledger it computes the same total holdings E the scorer's equity curve uses (BTC balance
plus every position at its latest close), and keeps the running peak of E.

- **Momentum.** For each asset, momentum = the sum over its last 9 candles of
  `(close - open) * 1e9 / open` (per candle floored), the asset's 9-candle return quoted in BTC.
- **Buy** (`{"action":"buy","pct":20}`): only when ALL of these hold —
  1. the asset's momentum > +1.0%,
  2. it has the highest momentum of all assets seen so far (cross-sectional filter),
  3. no position is held in any asset (one position at a time),
  4. total holdings are within 0.1% of their running peak (drawdown gate).
- **Sell** (`{"action":"sell","pct":100}`): a held position is sold when total holdings fall more
  than 0.1% below their running peak.
- Everything else is `{"action":"hold"}`. Any line the bot cannot read is answered hold.

## Why

The practice window's alt candles quoted in BTC are strongly mean-reverting at one step but the
portfolio curve, not the asset, is what is scored (final BTC times 1 minus worst drawdown). Chasing
every up candle pays ~0.62 BTC (the momentum baseline) because the 0.3% fee compounds over ~440
trades and the drawdown term dominates. Gating entries on the portfolio's own drawdown keeps the
worst drawdown at tens of ppm, so the score stays near the 1 BTC the bot starts with: ~0.9984 on
the practice window (2 trades, worst drawdown 806 ppm).
