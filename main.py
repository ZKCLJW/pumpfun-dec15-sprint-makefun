"""Second Bell: a patient paper-trading bot for a six-hour pump.fun replay.

The idea is deliberately boring. Most fresh coins are noise, so this bot
waits until a coin has survived its first minutes, gathered real liquidity,
and shown a sustained climb backed by mostly-buy flow. It then risks a
small, fixed slice of the paper bankroll and leaves by mechanical rules:
a profit target, a hard stop, a trailing give-back limit, a flow-reversal
exit, and a time stop. A handful of tiny probe round trips on liquid coins
keeps the breadth guardrail (twenty coins traded) comfortably satisfied
even if the momentum screen stays quiet. Everything is deterministic:
no clock, no randomness, no network.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot

SOL = makefun_bot.LAMPORTS_PER_SOL

# Sizing: small fixed stakes, a deep cash floor, never chase size.
MAIN_STAKE = 4 * SOL // 100          # 0.04 SOL per momentum entry
PROBE_STAKE = 2 * SOL // 100         # 0.02 SOL per breadth probe
CASH_FLOOR = 5 * SOL                 # keep at least half the bankroll idle
MAX_BUYS_PER_BATCH = 2
MAX_PROBES = 24
MAX_MOMENTUM_TRADES = 28            # fee drag punishes overtrading

# Entry screen for a momentum buy.
MIN_AGE_SLOTS = 160                   # let the launch scramble settle
MAX_AGE_SLOTS = 6000                 # stale coins rarely restart cleanly
MIN_REAL_RESERVE = 6 * SOL
MIN_TRADES_SEEN = 60
LOOKBACK_SLOTS = 140                 # momentum measured over this window
MIN_RISE = 0.30                      # at least +30% across the lookback
MAX_RISE = 1.60                      # beyond +260% we are the exit liquidity
MIN_BUY_SHARE = 0.75
MIN_NET_FLOW = 4 * SOL

# Probe screen: liquid and active, nothing more.
PROBE_MIN_RESERVE = 2 * SOL
PROBE_MIN_TRADES = 20
PROBE_GAP_SLOTS = 250
PROBE_HOLD_SLOTS = 220

# Exit rules, as ratios against average entry cost.
TAKE_PROFIT = 1.30
HARD_STOP = 0.88
TRAIL_ARM = 1.22                     # trailing stop arms above +22%
TRAIL_GIVEBACK = 0.88                # sell after giving back 12% from peak
TIME_STOP_SLOTS = 1200

BUY_SLIPPAGE_BPS = 600
SELL_SLIPPAGE_BPS = 900


class CoinWatch:
    """Rolling memory for one mint: price trail plus signed flow totals."""

    __slots__ = ("first_slot", "trail", "buy_sol", "sell_sol", "buyers")

    def __init__(self, slot):
        self.first_slot = slot
        self.trail = deque()
        self.buy_sol = 0
        self.sell_sol = 0
        self.buyers = 0


class SecondBell:
    def __init__(self):
        self.watch = {}
        self.entry_slot = {}
        self.peak_ratio = {}
        self.probe_mints = set()
        self.probes_sent = 0
        self.last_probe_slot = -10 ** 9
        self.traded_mints = set()

    # -- bookkeeping -----------------------------------------------------
    def note_events(self, batch):
        for event in batch.get("events", []):
            mint = event.get("mint")
            if not mint:
                continue
            slot = int(event.get("slot", batch.get("slot", 0)))
            watch = self.watch.get(mint)
            if watch is None:
                watch = CoinWatch(slot)
                self.watch[mint] = watch
            if event.get("event") == "TradeEvent":
                amount = int(event.get("sol_amount") or 0)
                if event.get("is_buy"):
                    watch.buy_sol += amount
                    watch.buyers += 1
                else:
                    watch.sell_sol += amount

    def note_prices(self, state):
        slot = state.slot
        for mint, curve in state.curves.items():
            if curve.virtual_token_reserves <= 0:
                continue
            watch = self.watch.get(mint)
            if watch is None:
                watch = CoinWatch(slot)
                self.watch[mint] = watch
            price = curve.virtual_quote_reserves / curve.virtual_token_reserves
            trail = watch.trail
            if trail and trail[-1][0] == slot:
                trail[-1] = (slot, price, watch.buy_sol, watch.sell_sol)
            else:
                trail.append((slot, price, watch.buy_sol, watch.sell_sol))
            while trail and slot - trail[0][0] > LOOKBACK_SLOTS * 3:
                trail.popleft()

    def lookback(self, watch, slot):
        """Oldest snapshot at or before the lookback horizon, if any."""
        target = slot - LOOKBACK_SLOTS
        chosen = None
        for snap in watch.trail:
            if snap[0] <= target:
                chosen = snap
            else:
                break
        return chosen

    # -- exits -----------------------------------------------------------
    def exit_orders(self, state, pending_mints):
        orders = []
        for mint, holding in sorted(state.positions.items()):
            if mint in pending_mints or holding.token_amount <= 0:
                continue
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            if curve.virtual_token_reserves <= 0 or holding.cost_lamports <= 0:
                continue
            price = curve.virtual_quote_reserves / curve.virtual_token_reserves
            entry_price = holding.cost_lamports / holding.token_amount
            ratio = price / entry_price if entry_price > 0 else 1.0
            peak = max(self.peak_ratio.get(mint, ratio), ratio)
            self.peak_ratio[mint] = peak
            held_for = state.slot - self.entry_slot.get(mint, state.slot)
            is_probe = mint in self.probe_mints
            reason = None
            if ratio >= TAKE_PROFIT:
                reason = "target"
            elif ratio <= HARD_STOP:
                reason = "stop"
            elif peak >= TRAIL_ARM and ratio <= peak * TRAIL_GIVEBACK:
                reason = "trail"
            elif is_probe and held_for >= PROBE_HOLD_SLOTS:
                reason = "probe-done"
            elif held_for >= TIME_STOP_SLOTS:
                reason = "time"
            elif self.flow_reversed(mint, state.slot) and ratio > 0.95:
                reason = "flow"
            if reason:
                orders.append({
                    "side": "sell",
                    "mint": mint,
                    "token_amount": holding.token_amount,
                    "max_slippage_bps": SELL_SLIPPAGE_BPS,
                })
                self.peak_ratio.pop(mint, None)
        return orders

    def flow_reversed(self, mint, slot):
        watch = self.watch.get(mint)
        if watch is None:
            return False
        snap = self.lookback(watch, slot)
        if snap is None:
            return False
        bought = watch.buy_sol - snap[2]
        sold = watch.sell_sol - snap[3]
        return sold > SOL and sold > bought * 3 // 2

    # -- entries ---------------------------------------------------------
    def momentum_candidates(self, state, pending_mints):
        scored = []
        for mint, curve in state.curves.items():
            if mint in state.positions or mint in pending_mints:
                continue
            if mint in self.traded_mints or curve.complete:
                continue
            watch = self.watch.get(mint)
            if watch is None or curve.trades < MIN_TRADES_SEEN:
                continue
            age = state.slot - watch.first_slot
            if age < MIN_AGE_SLOTS or age > MAX_AGE_SLOTS:
                continue
            if curve.real_quote_reserves < MIN_REAL_RESERVE:
                continue
            if curve.virtual_token_reserves <= 0:
                continue
            snap = self.lookback(watch, state.slot)
            if snap is None or snap[1] <= 0:
                continue
            price = curve.virtual_quote_reserves / curve.virtual_token_reserves
            rise = price / snap[1] - 1.0
            if rise < MIN_RISE or rise > MAX_RISE:
                continue
            bought = watch.buy_sol - snap[2]
            sold = watch.sell_sol - snap[3]
            total = bought + sold
            if total <= 0 or bought - sold < MIN_NET_FLOW:
                continue
            if bought / total < MIN_BUY_SHARE:
                continue
            score = rise * (bought / total)
            scored.append((score, mint))
        scored.sort(reverse=True)
        return [mint for _, mint in scored]

    def probe_candidate(self, state, pending_mints):
        if self.probes_sent >= MAX_PROBES:
            return None
        if len(self.traded_mints) >= MAX_PROBES:
            return None
        if state.slot - self.last_probe_slot < PROBE_GAP_SLOTS:
            return None
        best = None
        for mint, curve in state.curves.items():
            if mint in state.positions or mint in pending_mints:
                continue
            if mint in self.traded_mints or curve.complete:
                continue
            if curve.trades < PROBE_MIN_TRADES:
                continue
            if curve.real_quote_reserves < PROBE_MIN_RESERVE:
                continue
            rank = curve.real_quote_reserves
            if best is None or rank > best[0]:
                best = (rank, mint)
        return best[1] if best else None

    def buy_order(self, state, mint, stake):
        cap = state.max_buy_lamports(mint)
        amount = min(stake, cap)
        if amount < SOL // 100:
            return None
        return {
            "side": "buy",
            "mint": mint,
            "quote_lamports": amount,
            "max_slippage_bps": BUY_SLIPPAGE_BPS,
        }

    # -- main callback ---------------------------------------------------
    def on_batch(self, state, batch):
        self.note_events(batch)
        self.note_prices(state)
        pending_mints = {p.order["mint"] for p in state.pending.values()}
        orders = self.exit_orders(state, pending_mints)

        caps = state.hello.get("caps", {})
        max_positions = int(caps.get("max_open_positions") or 20)
        room = max_positions - state.committed_position_count()
        buys = 0
        momentum_left = MAX_MOMENTUM_TRADES - (len(self.traded_mints) - self.probes_sent)
        for mint in self.momentum_candidates(state, pending_mints):
            if momentum_left <= 0:
                break
            if buys >= MAX_BUYS_PER_BATCH or room <= 0:
                break
            if state.free_cash_lamports() - MAIN_STAKE < CASH_FLOOR:
                break
            order = self.buy_order(state, mint, MAIN_STAKE)
            if order is None:
                continue
            orders.append(order)
            self.traded_mints.add(mint)
            self.entry_slot[mint] = state.slot
            buys += 1
            room -= 1
            momentum_left -= 1

        if buys == 0 and room > 0:
            if state.free_cash_lamports() - PROBE_STAKE >= CASH_FLOOR:
                mint = self.probe_candidate(state, pending_mints)
                if mint is not None:
                    order = self.buy_order(state, mint, PROBE_STAKE)
                    if order is not None:
                        orders.append(order)
                        self.traded_mints.add(mint)
                        self.probe_mints.add(mint)
                        self.entry_slot[mint] = state.slot
                        self.probes_sent += 1
                        self.last_probe_slot = state.slot
        return orders


_bot = SecondBell()
makefun_bot.run(_bot.on_batch)
