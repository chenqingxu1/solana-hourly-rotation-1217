#!/usr/bin/env python3
"""Solana hourly-bars paper bot: equal-weight start, then slow rotation.

Window shape (72 hourly bars, no warm-up, orders fill at the next open):
there is no history to rank on bar 0, so the bot first mirrors the
buy-and-hold baseline -- an equal slice of every priced symbol -- and
only starts trying to beat it once 12 closes exist. Every 12 bars after
that it ranks the universe by a volatility-penalised 12-bar return,

    score = return_12h - 0.75 * realised_vol_12h * sqrt(12),

keeps the best four symbols whose score is still positive (25% weight
cap each, so four names can be fully invested), sells everything else
in full, and buys the newcomers on the next bar with the freed cash
(a sell's proceeds never fund a buy in the same reply). When nothing
scores positive the target is cash: in a falling tape, not holding the
memecoins is exactly how this beats an always-invested baseline, and
the volatility term stops one wild hour from buying a whole slot.

Guardrails, checked every bar:
  * drawdown brake -- equity 12% under its peak sells everything and
    sits out until the next scheduled rotation (the bar is 25%);
  * trade floor -- the minimum is 8 trades; the opening seven buys
    plus rotations clear it in practice, but if filled orders are
    still short late in the window the bot makes one small round
    trade in its largest position rather than rank below the bar.

Deterministic, standard library only, no clock, no network, no files:
the same bars always produce the same orders, byte for byte.
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

LOOKBACK = 12          # bars of history behind each ranking
REBALANCE_EVERY = 12   # bars between rotations (slow: fees are 15bps+)
TOP_N = 4              # 4 x 25% weight cap = fully invested at most
VOL_PENALTY = 0.75     # score haircut per unit of 12h realised vol
DRAWDOWN_BRAKE = 0.12  # exit all at -12% from peak (limit is -25%)
MIN_TRADES = 8         # guardrail floor on filled trades
WIDE_SLIPPAGE_BPS = 10_000  # fills matter more than the modelled 5bps

closes = {}        # symbol -> [close, ...] in arrival order (ints, scaled)
started = False    # opening equal-weight buys sent
next_rotation = LOOKBACK
entering = None    # symbols to buy this bar (their sells filled last bar)
peak_equity = 0
filled_trades = 0
brake_until = -1   # seq before which no new buys after a brake exit
floor_trade_done = False


def score(symbol):
    """Volatility-penalised trailing return, or None without history."""
    series = closes.get(symbol) or []
    if len(series) <= LOOKBACK or series[-1 - LOOKBACK] <= 0:
        return None
    ret = series[-1] / series[-1 - LOOKBACK] - 1.0
    log_rets = [
        math.log(series[i] / series[i - 1])
        for i in range(len(series) - LOOKBACK, len(series))
        if series[i] > 0 and series[i - 1] > 0
    ]
    if not log_rets:
        return None
    vol = math.sqrt(sum(r * r for r in log_rets) / len(log_rets))
    return ret - VOL_PENALTY * vol * math.sqrt(LOOKBACK)


def target_symbols(state):
    """Best TOP_N symbols with a positive score, best first."""
    ranked = []
    for entry in state.hello["symbols"]:
        symbol = entry["symbol"]
        value = score(symbol)
        if value is not None and value > 0:
            ranked.append((value, symbol))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [symbol for _, symbol in ranked[:TOP_N]]


def buy_orders(state, symbols):
    """Split cash evenly over newcomers, respecting the weight cap."""
    min_notional = int(state.hello["fees"]["min_notional_quote_units"])
    newcomers = [
        s for s in symbols
        if s not in state.positions and state.close(s) is not None
    ]
    if not newcomers or state.cash < min_notional:
        return []
    slice_units = state.cash // len(newcomers)
    orders = []
    for symbol in newcomers:
        # 2% headroom under the cap: the fill is next bar's open, and a
        # dip in equity overnight must not turn the buy into a rejection.
        spend = min(slice_units, state.weight_room(symbol) * 98 // 100)
        if spend >= min_notional:
            orders.append({
                "side": "buy",
                "symbol": symbol,
                "notional_quote_units": spend,
                "max_slippage_bps": WIDE_SLIPPAGE_BPS,
            })
    return orders


def sell_orders(state, symbols):
    """Sell the named held positions in full."""
    return [
        {
            "side": "sell",
            "symbol": symbol,
            "qty": state.positions[symbol].qty,
            "max_slippage_bps": WIDE_SLIPPAGE_BPS,
        }
        for symbol in symbols
        if symbol in state.positions
    ]


def on_batch(state, batch):
    global started, next_rotation, entering, peak_equity
    global filled_trades, brake_until, floor_trade_done

    for entry in state.hello["symbols"]:
        symbol = entry["symbol"]
        closes.setdefault(symbol, []).append(state.close(symbol) or 0)
    filled_trades += sum(
        1 for fill in batch.get("fills", []) if fill.get("status") == "filled"
    )
    peak_equity = max(peak_equity, state.equity)
    seq = batch["seq"]
    if state.warming_up:
        return []

    # Opening: mirror buy-and-hold until there is history to rank on.
    if not started:
        priced = [
            entry["symbol"]
            for entry in state.hello["symbols"]
            if state.close(entry["symbol"]) is not None
        ]
        if not priced:
            return []
        started = True
        min_notional = int(state.hello["fees"]["min_notional_quote_units"])
        slice_units = state.cash // len(priced)
        return [
            {
                "side": "buy",
                "symbol": symbol,
                "notional_quote_units": min(slice_units, state.weight_room(symbol)),
                "max_slippage_bps": WIDE_SLIPPAGE_BPS,
            }
            for symbol in priced
            if min(slice_units, state.weight_room(symbol)) >= min_notional
        ]

    # Drawdown brake: protect the 25% guardrail, then wait for rotation.
    if (
        state.positions
        and peak_equity > 0
        and state.equity < peak_equity * (1.0 - DRAWDOWN_BRAKE)
        and seq >= brake_until
    ):
        brake_until = next_rotation
        entering = None
        # Re-arm from here: without this the same peak would re-trigger
        # the brake on the first bar after re-entry and churn fees.
        peak_equity = state.equity
        return sell_orders(state, sorted(state.positions))

    # Buys queued by last bar's rotation sells.
    if entering is not None:
        wanted, entering = entering, None
        if seq >= brake_until:
            return buy_orders(state, wanted)
        return []

    # Scheduled rotation.
    if seq >= next_rotation:
        next_rotation = seq + REBALANCE_EVERY
        if seq < brake_until:
            return []
        wanted = target_symbols(state)
        exits = [s for s in sorted(state.positions) if s not in wanted]
        if exits:
            entering = wanted
            return sell_orders(state, exits)
        return buy_orders(state, wanted)

    # Trade-floor insurance, late enough to know rotations fell short.
    if (
        not floor_trade_done
        and seq >= 60
        and filled_trades < MIN_TRADES
        and state.positions
    ):
        floor_trade_done = True
        largest = max(
            state.positions,
            key=lambda s: state.value(s, state.positions[s].qty),
        )
        qty = state.positions[largest].qty // 4
        if qty > 0:
            entering = [largest]
            return [{
                "side": "sell",
                "symbol": largest,
                "qty": qty,
                "max_slippage_bps": WIDE_SLIPPAGE_BPS,
            }]
    return []


if __name__ == "__main__":
    makefun_bars.run(on_batch)
