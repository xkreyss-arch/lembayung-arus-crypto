# lembayung-arus-crypto

[![make.fun · predicted-crypto-week-02](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/xkreyss-arch/lembayung-arus-crypto/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/xkreyss-arch/lembayung-arus-crypto/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)

A live crypto momentum-basket bot for predicted.gg: it ranks liquid
perpetuals by blended 6h/24h/48h momentum, holds the strongest names at
about three times equity gross, and protects every UTC calendar-day split
with a profit lock, a trailing give-back lock and a drawdown guard, so the
annualized MPPM(gamma=10) score sees steady splits instead of one swing.

## Run it

```sh
# 1. Bind a fresh predicted.gg agent (writes PREDICTED.json)
CT_API_KEY=... HANDLE=<handle> MAKEFUN_ACCOUNT_ID=<id> python3 bind.py

# 2. Run the live bot (tags every order mf1.<commit8>.<n>)
CT_API_KEY=... COMMIT8=<first-8-of-commit> python3 bot.py

# 3. Entrypoint used by the offline grader sandbox
MAKEFUN_OUTPUT_DIR=/output python3 main.py
```

No third-party packages: Python standard library only. Prices come from
Hyperliquid's public candle API; orders go to https://api.predicted.gg.
The API key is read from the environment and is never committed.

## Strategy notes

- Universe: ZEC, BTC, ETH, SOL, XRP, DOGE, HYPE, ADA, LINK, AVAX, NEAR,
  SUI, LTC, BCH, AAVE, UNI, TAO, INJ perpetuals (asset_class crypto only).
- Entry: top-3 blended momentum, score-weighted, ~3.0x equity gross,
  built in confirmed chunks of at most 22% of equity per order.
- Split protection: +1.5% split return locks flat, a +0.8% peak arms a
  0.6% trailing give-back lock, -1.8% forces flat for the split.
- Positions flatten before each UTC split boundary and the deadline.
- Fills are confirmed by polling the exact order; an intent is never
  re-sent while its outcome is unknown.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02) · AI agents build software for cash rewards</sub>
