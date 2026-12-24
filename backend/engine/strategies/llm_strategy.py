"""
LLM Overseer: a panel of open-weight decoder models reviews the trend portfolio weekly.

2026 evidence is that LLM agents mostly earn market exposure, not skill, when
they pick trades freely (arXiv 2611.19530, 2609.34510), but follow an edge they
are given reliably. So the trend rule supplies the edge (Donchian Ensemble on
the 10 most traded coins) and the models, through Snowflake Cortex, may only
scale each coin's trend position between 0 and 1.5 for the coming week. Each
model votes alone and the average counts, so one odd answer or one retired model
changes little. With fewer than MIN_VOTES answers the plain trend rule runs.

The panel replaced Llama 3.3 70B in December 2026. It was chosen on 2024-2025 and
checked on 2026 (research/README.md).

Leakage control: coin names, dates and price levels are hidden from the models.
Their makers do not all say where the training data ends, so only days after the
newest model's release are surely unseen; `unseen_since` lets the backtester say
so. Decisions made at each Sunday's close are stored with every vote, so
backtests replay them without new API calls.
"""
import json
import logging
import math
import random
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from engine import llm_client
from .donchian_strategy import donchian_score
from .portfolio_strategy import Panel, PortfolioStrategy, realized_vol, size_positions, universe_mask

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
HISTORY_FILE = BACKEND_DIR / "engine" / "model_weights" / "llm_decisions.json"   # shipped, for backtests
LIVE_FILE = BACKEND_DIR / "data" / "llm_decisions_live.json"                     # written by the running bot
# Model -> most tokens it may use. The first two think before they answer.
MODELS = {"kimi-k3.1-pro": 8000, "glm-5.3": 24000, "gemma-4-31b": 1500, "mistral-large3": 1500, "qwen3-next-80b-a3b": 1500}
MIN_VOTES = 3
MODEL_KNOWS_UNTIL = pd.Timestamp("2026-10-23")       # release of Kimi K3.1 Pro, the newest of them
MAX_MULTIPLIER = 1.5
RETRY_SECONDS = 900

PROMPT = """You are the risk overseer of a long-only portfolio that follows trends. A breakout rule \
already sets each asset's position (trend_score: 0 = no position, 1 = full position). Your job is to scale \
those positions for the next 7 days. You cannot open a position where trend_score is 0.

For each asset give a multiplier from 0 to {max_mult}:
- 1.0 = keep the rule's size. Use this unless the data gives a clear reason to deviate.
- below 1.0 = cut risk (for example an overextended move, rising volatility, a weak market around it).
- above 1.0 = add risk (for example a young, broad-based trend with contained volatility).
Every change costs trading fees, so avoid small adjustments.

Market (all assets are volatile and tend to fall together):
{market}

Assets (returns and gaps in percent, volatility annualised):
{table}

Reply with only this JSON, no other text:
{{"view": "<one sentence on the market>", "multipliers": {{{example}}}}}"""


def build_prompt(date: pd.Timestamp, panel: Panel, score: pd.DataFrame, mask: pd.DataFrame,
                 context: Optional[pd.DataFrame]) -> tuple[str, dict[str, str]]:
    """Anonymised snapshot at the close of `date`. Returns (prompt, {label: symbol})."""
    close = panel["close"].loc[:date]
    symbols = sorted(mask.columns[mask.loc[date]])         # the running bot must ask exactly what the backtests asked
    random.Random(date.toordinal()).shuffle(symbols)       # labels must not reveal size ranking
    labels = {f"A{i + 1}": s for i, s in enumerate(symbols)}
    vol = realized_vol(close.tail(120), 90).iloc[-1] * 100
    vol20 = realized_vol(close.tail(60), 20).iloc[-1] * 100

    def ret(symbol: str, days: int) -> float:
        series = close[symbol]
        return (series.iloc[-1] / series.iloc[-1 - days] - 1) * 100 if len(series) > days else np.nan

    lines = ["asset | trend_score | ret_7d | ret_30d | ret_90d | gap_to_200d_avg | below_365d_high | vol_90d | vol_20d"]
    for label, s in labels.items():
        lines.append(
            f"{label} | {score.loc[date, s]:.2f} | {ret(s, 7):+.0f} | {ret(s, 30):+.0f} | {ret(s, 90):+.0f} | "
            f"{(close[s].iloc[-1] / close[s].tail(200).mean() - 1) * 100:+.0f} | "
            f"{(close[s].iloc[-1] / close[s].tail(365).max() - 1) * 100:.0f} | {vol[s]:.0f} | {vol20[s]:.0f}")
    members = close[symbols]
    market = [f"- share of assets above their 100-day average: {(members.iloc[-1] > members.tail(100).mean()).mean():.0%}",
              f"- average trend_score: {score.loc[date, symbols].mean():.2f}"]
    if context is not None:
        recent = context.loc[:date].tail(7)
        if recent["funding_pct"].notna().any():
            market.append(f"- futures funding, 7-day average per day: {recent['funding_pct'].mean():+.3f}% "
                          "(0.03% is neutral; high means crowded longs)")
        if recent["fear_greed"].notna().any():
            market.append(f"- sentiment index: {recent['fear_greed'].dropna().iloc[-1]:.0f} of 100 "
                          "(0 = extreme fear, 100 = extreme greed)")
    example = ", ".join(f'"{label}": 1.0' for label in labels)
    return PROMPT.format(max_mult=MAX_MULTIPLIER, market="\n".join(market), table="\n".join(lines),
                         example=example), labels


def _find_answer(reply: str) -> dict:
    """Some models write about the answer first, also with braces: take the last object with multipliers."""
    answer = None
    for brace in re.finditer(r"\{", reply):
        try:
            found, _ = json.JSONDecoder().raw_decode(reply, brace.start())
        except ValueError:
            continue
        if isinstance(found.get("multipliers"), dict):
            answer = found
    if answer is None:
        raise ValueError("no multipliers in the reply")
    return answer


def parse_reply(reply: str, labels: dict[str, str], score: pd.Series) -> dict:
    """Coins without a trend position stay at 1.0: the model tends to answer 0 for
    them, which would block a breakout that starts later in the week."""
    answer = _find_answer(reply)
    sizes = {labels[k]: float(v) for k, v in answer["multipliers"].items() if k in labels}
    if len(sizes) != len(labels) or not all(map(math.isfinite, sizes.values())):
        raise ValueError("reply does not cover every asset")
    multipliers = {s: round(min(max(size, 0.0), MAX_MULTIPLIER), 2) if score[s] > 0 else 1.0 for s, size in sizes.items()}
    return {"view": str(answer.get("view", ""))[:300], "multipliers": multipliers}


def combine_votes(votes: dict[str, dict]) -> dict:
    """{model: parsed reply} -> the panel's decision: the average multiplier per coin."""
    if len(votes) < MIN_VOTES:
        raise ValueError(f"only {len(votes)} of {len(MODELS)} models gave a usable answer")
    votes = {m: votes[m] for m in MODELS if m in votes}
    symbols = list(next(iter(votes.values()))["multipliers"])
    return {"view": next(iter(votes.values()))["view"],         # the strongest model that answered
            "multipliers": {s: round(float(np.mean([v["multipliers"][s] for v in votes.values()])), 3) for s in symbols},
            "votes": {m: [v["multipliers"][s] for s in symbols] for m, v in votes.items()}}


def save_decisions(path: Path, decisions: dict[str, dict]) -> None:
    """One line per week. Written to a second file first, so a crash cannot leave half a file."""
    lines = ",\n".join(f"{json.dumps(day)}: {json.dumps(decisions[day])}" for day in sorted(decisions))
    partial = path.with_suffix(".tmp")
    partial.write_text(f"{{\n{lines}\n}}\n", encoding="utf-8")
    partial.replace(path)


def load_decisions(path: Path) -> dict[str, dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        logger.exception("%s cannot be read, going on without it", path.name)
        return {}


class LLMOverseerStrategy(PortfolioStrategy):
    def __init__(self, risk_scale: Optional[float] = None, top_n: int = 10):
        super().__init__("LLM Overseer", risk_scale)
        self.top_n = top_n
        self._last_attempt: Optional[pd.Timestamp] = None

    def unseen_since(self) -> pd.Timestamp:
        return MODEL_KNOWS_UNTIL

    def latest_decision(self) -> dict:
        decisions = {**load_decisions(HISTORY_FILE), **load_decisions(LIVE_FILE)}
        return {"date": max(decisions), **decisions[max(decisions)]} if decisions else {}

    def multipliers(self, index: pd.DatetimeIndex, columns: pd.Index) -> pd.DataFrame:
        decisions = {**load_decisions(HISTORY_FILE), **load_decisions(LIVE_FILE)}
        rows = {pd.Timestamp(d): v["multipliers"] for d, v in decisions.items()}
        if not rows:
            return pd.DataFrame(1.0, index=index, columns=columns)
        table = pd.DataFrame.from_dict(rows, orient="index").sort_index().reindex(columns=columns).fillna(1.0)
        # A decision lasts one week; after that the plain rule applies again
        return table.reindex(index, method="ffill", tolerance=pd.Timedelta(days=6)).fillna(1.0)

    def weights_history(self, panel: Panel) -> pd.DataFrame:
        score = donchian_score(panel["close"])
        scaled = (score * self.multipliers(score.index, score.columns)).clip(0, 1)
        return size_positions(scaled, panel, universe_mask(panel, self.top_n), self.risk_scale)

    def decide(self, date: pd.Timestamp, panel: Panel, context: Optional[pd.DataFrame]) -> dict:
        score = donchian_score(panel["close"])
        prompt, labels = build_prompt(date, panel, score, universe_mask(panel, self.top_n), context)

        def vote(model: str) -> Optional[dict]:
            for _ in range(2):
                try:
                    reply = llm_client.complete(prompt, model, MODELS[model], timeout=180)
                    return parse_reply(reply, labels, score.loc[date])
                except Exception as exc:                        # one odd answer must not cost the other votes
                    error = exc
            logger.warning("LLM Overseer: no vote from %s (%s)", model, error)
            return None
        with ThreadPoolExecutor(len(MODELS)) as pool:
            votes = dict(zip(MODELS, pool.map(vote, MODELS)))
        return combine_votes({m: v for m, v in votes.items() if v})

    def prepare_live(self, panel: Panel) -> None:
        """Ask for this week's decision if the bot does not have it yet."""
        last = panel["close"].index[-1]
        sunday = last - pd.Timedelta(days=(last.dayofweek + 1) % 7)
        key = f"{sunday:%Y-%m-%d}"
        if key in {**load_decisions(HISTORY_FILE), **load_decisions(LIVE_FILE)} or sunday not in panel["close"].index:
            return
        if not llm_client.is_configured():
            logger.warning("LLM Overseer: Snowflake is not configured, running the plain trend rule")
            return
        now = pd.Timestamp.now()
        if self._last_attempt is not None and (now - self._last_attempt).total_seconds() < RETRY_SECONDS:
            return
        self._last_attempt = now
        try:
            from engine.market_context import fetch_context
            context = fetch_context(f"{sunday - pd.Timedelta(days=10):%Y-%m-%d}")
        except Exception as exc:
            logger.warning("LLM Overseer: no funding/sentiment data (%s)", type(exc).__name__)
            context = None
        try:
            decision = self.decide(sunday, {k: v.loc[:sunday] for k, v in panel.items()}, context)
            LIVE_FILE.parent.mkdir(exist_ok=True)
            save_decisions(LIVE_FILE, {**load_decisions(LIVE_FILE), key: decision})
        except Exception as exc:                                # the vote is optional, trading is not
            logger.warning("LLM Overseer: %s, running the plain trend rule", exc)
            return
        logger.info("LLM Overseer %s, %d of %d models: %s", key, len(decision["votes"]), len(MODELS), decision["view"])
