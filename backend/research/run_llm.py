"""Collect the LLM panel's weekly votes for the backtest (resumable).

    set SNOWFLAKE_ENV_FILE=...   then   python -m research.run_llm --start 2024-01-01
    python -m research.run_llm --models gemma-4-31b mistral-large3 qwen3-next-80b-a3b

The three models in the second line cost next to nothing. Kimi and GLM think before they answer:
together about 5 Snowflake credits per 100 weeks.

Weeks before September 2018 use the prices from before Binance (engine/early_history.py).
Weeks in which no coin has a trend position are skipped there: the models have nothing to scale.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from engine import llm_client
from engine.early_history import BINANCE_ERA, load_early_panel
from engine.market_context import fetch_context
from engine.strategies.donchian_strategy import donchian_score
from engine.strategies.llm_strategy import (HISTORY_FILE, MIN_VOTES, MODELS, LLMOverseerStrategy, build_prompt,
                                            combine_votes, load_decisions, parse_reply, save_decisions)
from engine.strategies.portfolio_strategy import universe_mask
from research.data import load_panel

WEEKS_PER_REQUEST = 26


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2010-07-18")
    parser.add_argument("--models", nargs="+", choices=list(MODELS), default=list(MODELS))
    parser.add_argument("--limit", type=int)
    parser.add_argument("--show-prompt", action="store_true")
    args = parser.parse_args()
    strategy = LLMOverseerStrategy()
    context = fetch_context("2018-02-01")                   # the sentiment index starts here, funding later
    early, recent = ((p, donchian_score(p["close"]), universe_mask(p, strategy.top_n))
                     for p in (load_early_panel(), load_panel()))

    def era(date):
        return early if date < BINANCE_ERA else recent

    def has_position(date):
        _, score, mask = era(date)
        return bool((score.loc[date] * mask.loc[date]).sum() > 0)

    sundays = [d for d in pd.date_range(args.start, recent[1].index[-1], freq="W-SUN") if d >= BINANCE_ERA or has_position(d)]
    questions = {}
    for date in sundays[:args.limit]:
        panel, score, mask = era(date)
        questions[f"{date:%Y-%m-%d}"] = (*build_prompt(date, {k: v.loc[:date] for k, v in panel.items()}, score, mask, context),
                                         score.loc[date])
    if args.show_prompt:
        print(next(iter(questions.values()))[0])

    votes = {day: {m: {"view": d["view"], "multipliers": dict(zip(d["multipliers"], v))} for m, v in d["votes"].items()}
             for day, d in load_decisions(HISTORY_FILE).items()}

    def ask(job):
        model, days = job
        try:
            replies = llm_client.complete_many([questions[d][0] for d in days], model, MODELS[model])
        except llm_client.LLMError as exc:
            return [(d, model, f"{exc}") for d in days]
        out = []
        for day, reply in zip(days, replies):
            try:
                out.append((day, model, parse_reply(reply, *questions[day][1:])))
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                out.append((day, model, f"{exc}"))
        return out

    for _ in range(3):
        jobs = []
        for model in args.models:
            missing = [d for d in questions if model not in votes.get(d, {})]
            jobs += [(model, missing[i:i + WEEKS_PER_REQUEST]) for i in range(0, len(missing), WEEKS_PER_REQUEST)]
        if not jobs:
            break
        failed = []
        with ThreadPoolExecutor(6) as pool:
            for day, model, vote in (row for rows in pool.map(ask, jobs) for row in rows):
                if isinstance(vote, str):
                    failed.append((day, model, vote))
                else:
                    votes.setdefault(day, {})[model] = vote
        save_decisions(HISTORY_FILE, {d: combine_votes(v) for d, v in votes.items() if len(v) >= MIN_VOTES})
        print(f"{sum(len(days) for _, days in jobs) - len(failed)} new votes, {len(failed)} failed", failed[:3], flush=True)


if __name__ == "__main__":
    main()
