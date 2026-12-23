"""Compare every strategy and baseline out of sample, after costs.

    python -m research.evaluate [--kronos folder_with_forecasts]

Uncertainty: paired block bootstrap (20-day blocks) of the Sharpe difference
versus the bot's existing BTC+ETH trend rule.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from engine.portfolio_backtester import performance, simulate
from engine.strategies.donchian_strategy import DonchianEnsembleStrategy, donchian_score
from engine.strategies.encoder_strategy import EncoderFilterStrategy
from engine.strategies.llm_strategy import LLMOverseerStrategy
from engine.strategies.portfolio_strategy import size_positions, universe_mask
from research import baselines
from research.data import load_panel

PERIODS = {"2022-2023": ("2022-01-01", "2023-12-31"), "2024-2026": ("2024-01-08", None),
           "Jul 2024-2026": ("2024-07-01", None)}
REFERENCE = "BTC+ETH Trend (existing)"


def kronos_weights(folder: Path, panel: dict, risk_scale: float) -> pd.DataFrame:
    """Cost-aware rule of arXiv 2606.00060: switch only if the forecast move beats 2x the cost."""
    forecasts = {}
    for path in folder.glob("kronos_*.json"):
        forecasts.update(json.loads(path.read_text()))
    table = pd.Series(forecasts)
    table.index = pd.MultiIndex.from_tuples([(pd.Timestamp(k.split("|")[0]), k.split("|")[1]) for k in table.index])
    table = table.unstack()
    state = pd.DataFrame(np.where(table > 0.003, 1.0, np.where(table < -0.003, 0.0, np.nan)), table.index, table.columns)
    score = state.ffill().fillna(0.0).reindex(columns=panel["close"].columns, fill_value=0.0)
    score = score.reindex(panel["close"].index, method="ffill").fillna(0.0)
    return size_positions(score, panel, universe_mask(panel, 10), risk_scale)


def sharpe(returns: np.ndarray) -> np.ndarray:
    return returns.mean(-1) / returns.std(-1) * np.sqrt(365)


def bootstrap_difference(a: pd.Series, b: pd.Series, draws: int = 4000, block: int = 20) -> tuple[float, float]:
    pair = pd.concat([a.pct_change(), b.pct_change()], axis=1).dropna().to_numpy()
    rng = np.random.default_rng(0)
    starts = rng.integers(0, len(pair), (draws, len(pair) // block + 1))
    index = ((starts[..., None] + np.arange(block)) % len(pair)).reshape(draws, -1)[:, :len(pair)]
    low, high = np.percentile(sharpe(pair[index, 0]) - sharpe(pair[index, 1]), [5, 95])
    return float(low), float(high)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--kronos", type=Path)
    parser.add_argument("--cost-multiple", type=float, default=1.0)
    parser.add_argument("--periods", nargs="*", help="only these periods (for development)")
    args = parser.parse_args()
    panel = load_panel()
    donchian, encoder, llm = DonchianEnsembleStrategy(), EncoderFilterStrategy(), LLMOverseerStrategy()
    books = {
        "BTC buy and hold": baselines.buy_and_hold(panel, ["BTC/USDT"]),
        "Equal-weight top 20": baselines.equal_weight_universe(panel),
        REFERENCE: baselines.btc_eth_trend(panel),
        "1 Donchian Ensemble": donchian.weights_history(panel),
        "2 Encoder Filter": encoder.weights_history(panel),
        "3 LLM Overseer": llm.weights_history(panel),
        "  (3 without the LLM)": DonchianEnsembleStrategy(top_n=llm.top_n).weights_history(panel),
    }
    books["Average of existing + 1"] = (books[REFERENCE] + books["1 Donchian Ensemble"]) / 2
    books["Average of 1-3"] = (books["1 Donchian Ensemble"] + books["2 Encoder Filter"] + books["3 LLM Overseer"]) / 3
    if args.kronos:
        books["Kronos-small forecasts"] = kronos_weights(args.kronos, panel, donchian.risk_scale)
    report = {}
    for period, (start, end) in PERIODS.items():
        if args.periods and period not in args.periods:
            continue
        print(f"\n== {period}\n{'':26s}{'return':>9s}{'CAGR':>8s}{'vol':>7s}{'Sharpe':>8s}{'max DD':>8s}{'expo':>6s}"
              f"{'turn/yr':>9s}   90% CI of Sharpe minus existing")
        runs = {}
        for name, weights in books.items():
            if ("LLM" in name or name == "Average of 1-3") and period == "2022-2023":
                continue                                    # the LLMs may know these years, and only three voted
            if "Kronos" in name and not period.startswith("Jul"):
                continue
            hold = "hold" in name or "Equal" in name
            runs[name] = simulate(weights, panel, start, end, stop_pct=0 if hold else 25,
                                  threshold=1e9 if "hold" in name else 0.2,
                                  fee_rate=0.001 * args.cost_multiple, slippage_bps=5 * args.cost_multiple)
        for name, run in runs.items():
            m = performance(run.equity)
            ci = "" if name == REFERENCE else "[%+.2f, %+.2f]" % bootstrap_difference(run.equity, runs[REFERENCE].equity)
            yearly = run.turnover / len(run.equity) * 365
            print(f"{name:26s}{m['return_pct']:8.1f}%{m['cagr_pct']:7.1f}%{m['vol_pct']:6.1f}%{m['sharpe']:8.2f}"
                  f"{m['max_drawdown_pct']:7.1f}%{run.exposure.mean():6.2f}{yearly:9.1f}   {ci}")
            by_year = run.equity.groupby(run.equity.index.year).last()
            previous = by_year.shift(1).fillna(run.equity.iloc[0])
            report.setdefault(period, {})[name.strip()] = {
                **{k: round(v, 2) for k, v in m.items()}, "exposure": round(float(run.exposure.mean()), 2),
                "by_year_pct": {str(y): round(float(v), 1) for y, v in ((by_year / previous - 1) * 100).items()}}
    if args.cost_multiple == 1.0 and not args.periods:
        (Path(__file__).parent / "results.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
