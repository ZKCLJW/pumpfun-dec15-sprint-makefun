# Second Bell

An entry for the make.fun competition **Pump.fun 6H Paper Sprint (Dec 15):
Free Entry, Top 10 Paid**
(`u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815`): a deterministic
paper-trading bot for the house `pumpfun-replay` template, ranked by net PnL
over a fresh six-hour pump.fun window. Paper money only; no real funds move.

## Strategy

Most fresh coins are noise, so Second Bell waits. A coin must survive its
first minutes, gather at least 3 SOL of real reserves, and climb at least
18% over a 140-slot lookback on mostly-buy flow before the bot risks a fixed
0.06 SOL stake. Half the 10 SOL bankroll always stays idle. Exits are
mechanical: +38% take-profit, -18% hard stop, a trailing give-back limit
once a trade is up 22%, a flow-reversal exit, and a 2000-slot time stop.
Small 0.02 SOL probes on liquid coins keep the twenty-coin breadth
guardrail satisfied even when the momentum screen stays quiet.

## Run it

The grader runs `python3 -P -s main.py` and speaks the `agent-fun/replay/v2`
protocol over stdin/stdout through the vendored shim in `vendor/`. No
network, no clock, no randomness; Python standard library only.

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815/ZKCLJW/pumpfun-dec15-sprint-makefun/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815/ZKCLJW/pumpfun-dec15-sprint-makefun/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815)
