"""Collect the LLM Overseer's weekly decisions for the backtest (resumable).

    set SNOWFLAKE_ENV_FILE=...   then   python -m research.run_llm --start 2018-09-01
"""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from engine import llm_client
from engine.market_context import fetch_context
from engine.strategies.donchian_strategy import donchian_score
from engine.strategies.llm_strategy import HISTORY_FILE, LLMOverseerStrategy, build_prompt, load_decisions, parse_reply
from engine.strategies.portfolio_strategy import universe_mask
from research.data import load_panel


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2018-09-01")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--show-prompt", action="store_true")
    args = parser.parse_args()
    panel, strategy = load_panel(), LLMOverseerStrategy()
    context = fetch_context(f"{pd.Timestamp(args.start) - pd.Timedelta(days=30):%Y-%m-%d}")
    score, mask = donchian_score(panel["close"]), universe_mask(panel, strategy.top_n)
    done = load_decisions(HISTORY_FILE)
    sundays = [d for d in score.loc[args.start:].index if d.dayofweek == 6 and f"{d:%Y-%m-%d}" not in done]
    sundays = sundays[:args.limit]
    if args.show_prompt:
        print(build_prompt(sundays[0], panel, score, mask, context)[0])

    def job(date):
        past = {k: v.loc[:date] for k, v in panel.items()}
        prompt, labels = build_prompt(date, past, score, mask, context)
        for _ in range(3):
            try:
                return f"{date:%Y-%m-%d}", parse_reply(llm_client.complete(prompt), labels, score.loc[date])
            except (llm_client.LLMError, ValueError, KeyError, TypeError, AttributeError) as exc:
                error = exc
        return f"{date:%Y-%m-%d}", f"FAILED {error}"

    with ThreadPoolExecutor(6) as pool:
        results = dict(pool.map(job, sundays))
    failed = {k: v for k, v in results.items() if isinstance(v, str)}
    done.update({k: v for k, v in results.items() if k not in failed})
    HISTORY_FILE.write_text(json.dumps(dict(sorted(done.items())), indent=1), encoding="utf-8")
    print(f"{len(results) - len(failed)} new decisions, {len(done)} in total, {len(failed)} failed", failed or "")


if __name__ == "__main__":
    main()
