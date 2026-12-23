"""Is the 50-day rule's lead over BTC+ETH Trend solid, and is half of each better?

    python -m research.data          # newest candles first
    python -m research.trend_mix     # about 1 minute

Pass marks, set before the results were seen:
1. 40 and 60 days must each beat BTC+ETH Trend in at least 3 of the 5 periods.
2. With doubled trading costs, the 50-day rule must still win at least 4 of 5.
3. Half and half must have a smaller largest drop than the 50-day rule in every period.
"""
from concurrent.futures import ProcessPoolExecutor

from engine import early_history
from engine.portfolio_backtester import performance, simulate
from engine.strategies.trend_mix_strategy import TrendMixStrategy
from research import periods

DAYS = (20, 30, 40, 45, 50, 55, 60, 70, 80, 100)
COSTS = (1, 2, 3)


def test_one(job):
    name, cost = job
    if name == "trend":
        rule = periods.STRATEGIES["btc_trend"][-1]
    elif name == "mix":
        rule = TrendMixStrategy().weights_history
    else:
        rule = periods.on_coins(periods.above(name))
    weights, row = periods.history(rule)[periods.PAIR], {}
    for period, start in periods.starts().items():
        share = early_history.MAX_VOLUME_SHARE if start < early_history.BINANCE_ERA else None
        result = performance(simulate(weights, periods.panels()[2], start, stop_pct=25, threshold=0.20, max_volume_share=share,
                                      fee_rate=0.001 * cost, slippage_bps=5 * cost).equity)
        row[period] = (result["return_pct"], result["max_drawdown_pct"])
    return job, row


def main():
    jobs = [(name, 1) for name in ("trend", "mix", *DAYS)]
    jobs += [(name, cost) for cost in COSTS[1:] for name in ("trend", "mix", 40, 50, 60)]
    with ProcessPoolExecutor(max_workers=6) as pool:
        rows = dict(pool.map(test_one, jobs))
    wins = {(name, cost): sum(row[p][0] > rows["trend", cost][p][0] for p in row) for (name, cost), row in rows.items()}
    for (name, cost), row in rows.items():
        print(f"{name:>6} costs x{cost} wins {wins[name, cost]}/5",
              *(f"| {period} {gain:>12,.0f}% {drop:>4.0f}%" for period, (gain, drop) in row.items()))
    smaller = all(rows["mix", 1][p][1] > rows[50, 1][p][1] for p in periods.PERIODS)      # drops are negative
    print("1. Nearby lengths:", "pass" if min(wins[40, 1], wins[60, 1]) >= 3 else "fail")
    print("2. Doubled costs: ", "pass" if wins[50, 2] >= 4 else "fail")
    print("3. Smaller drops: ", "pass" if smaller else "fail")


if __name__ == "__main__":
    main()
