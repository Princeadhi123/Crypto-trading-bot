"""Collect the LLM Overseer's weekly decisions for the backtest (resumable).

    set SNOWFLAKE_ENV_FILE=...   then   python -m research.run_llm

Weeks before September 2018 use the prices from before Binance (engine/early_history.py).
Weeks in which no coin has a trend position are skipped there: the model has nothing to scale.
"""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from engine import llm_client
from engine.early_history import BINANCE_ERA, load_early_panel
from engine.market_context import fetch_context
from engine.strategies.donchian_strategy import donchian_score
from engine.strategies.llm_strategy import HISTORY_FILE, LLMOverseerStrategy, build_prompt, load_decisions, parse_reply
from engine.strategies.portfolio_strategy import universe_mask
from research.data import load_panel


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2010-07-18")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--show-prompt", action="store_true")
    args = parser.parse_args()
    strategy = LLMOverseerStrategy()
    context = fetch_context("2018-02-01")                   # the sentiment index starts here, funding later
    done = load_decisions(HISTORY_FILE)
    early, recent = ((p, donchian_score(p["close"]), universe_mask(p, strategy.top_n))
                     for p in (load_early_panel(), load_panel()))

    def era(date):
        return early if date < BINANCE_ERA else recent

    def has_position(date):
        _, score, mask = era(date)
        return bool((score.loc[date] * mask.loc[date]).sum() > 0)
    last = recent[1].index[-1]
    sundays = [d for d in pd.date_range(args.start, last, freq="W-SUN")
               if f"{d:%Y-%m-%d}" not in done and (d >= BINANCE_ERA or has_position(d))]
    sundays = sundays[:args.limit]
    if args.show_prompt:
        panel, score, mask = era(sundays[0])
        print(build_prompt(sundays[0], panel, score, mask, context)[0])

    def job(date):
        panel, score, mask = era(date)
        past = {k: v.loc[:date] for k, v in panel.items()}
        prompt, labels = build_prompt(date, past, score, mask, context)
        for _ in range(3):
            try:
                return f"{date:%Y-%m-%d}", parse_reply(llm_client.complete(prompt), labels, score.loc[date])
            except (llm_client.LLMError, ValueError, KeyError, TypeError, AttributeError) as exc:
                error = exc
        return f"{date:%Y-%m-%d}", f"FAILED {error}"

    with ThreadPoolExecutor(8) as pool:
        results = dict(pool.map(job, sundays))
    failed = {k: v for k, v in results.items() if isinstance(v, str)}
    done.update({k: v for k, v in results.items() if k not in failed})
    HISTORY_FILE.write_text(json.dumps(dict(sorted(done.items())), indent=1), encoding="utf-8")
    print(f"{len(results) - len(failed)} new decisions, {len(done)} in total, {len(failed)} failed", failed or "")


if __name__ == "__main__":
    main()
