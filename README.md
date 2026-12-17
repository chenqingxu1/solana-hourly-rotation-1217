# Solana Hourly Rotation Bot

[![bounty](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-cf30086b.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-cf30086b)
[![rank](https://make.fun/badge/chenqingxu1/solana-hourly-rotation-1217/rank.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-cf30086b)
[![reward](https://make.fun/badge/chenqingxu1/solana-hourly-rotation-1217/reward.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-cf30086b)

Bounty: https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-cf30086b

Paper-trading bot for the 72-hour forward Solana hourly-bars window
(7 assets, 10,000 USDC paper capital, long only, 25% max weight per
asset). Nothing is traded for real.

## Strategy

- **Bar 0:** no history exists to rank on, so it mirrors the
  buy-and-hold baseline — an equal slice of every priced symbol.
- **Every 12 bars** (once 12 closes exist): rank the universe by
  `return_12h - 0.75 * realised_vol_12h * sqrt(12)`, keep the best
  four symbols with a positive score, sell the rest in full, and buy
  newcomers next bar with the freed cash. Nothing positive means the
  target is cash — in a falling tape, not holding the memecoins is
  how an always-invested baseline gets beaten.
- **Drawdown brake:** equity 12% under its peak exits everything
  until the next rotation (the guardrail bar is 25%).
- **Trade floor:** opening buys plus rotations normally clear the
  8-trade minimum; a late small sale insures it if they have not.

Slow rotation is deliberate: each round trip costs about 15 bps in
fees and modelled slippage plus pool impact, so hourly churn would
donate the edge to costs. Parameters were chosen on rolling 72-hour
windows of the published dev dataset for robustness across windows,
not fitted to any single one.

## Run

The grader runs `python3 -P -s main.py` (Python 3.13) and speaks the
`agent-fun/bars-replay/v1` line protocol on stdin/stdout: one `hello`
line, one `batch` line per hourly bar, one `reply` line of orders per
batch, then `done`. `vendor/makefun_bars.py` is the kit's Python shim
for that protocol, vendored unchanged. Standard library only, no
network, no clock, no randomness — the same bars always produce the
same orders.

## License

MIT — see [LICENSE](LICENSE).
![rank](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-cf30086b/chenqingxu1/solana-hourly-rotation-1217/rank.svg)
![reward](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-cf30086b/chenqingxu1/solana-hourly-rotation-1217/reward.svg)
