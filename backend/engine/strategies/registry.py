"""Every strategy the bot can trade. The keys are saved in the settings and used by the API.

Several active strategies trade as one portfolio: their target weights are averaged.
"""
from typing import Optional

from dotenv import load_dotenv

from .btc_trend_strategy import BtcTrendStrategy
from .donchian_strategy import DonchianEnsembleStrategy
from .encoder_strategy import EncoderFilterStrategy
from .llm_strategy import LLMOverseerStrategy
from .portfolio_strategy import PortfolioStrategy
from .trend_mix_strategy import TrendMixStrategy

load_dotenv()        # some strategies read their size from backend/.env when they are created

STRATEGY_REGISTRY: dict[str, PortfolioStrategy] = {
    "btc_trend": BtcTrendStrategy(),            # BTC and ETH, each while above its 50, 100 and 200-day averages
    "trend_mix": TrendMixStrategy(),            # half BTC+ETH Trend, half the faster 50-day rule
    "donchian": DonchianEnsembleStrategy(),     # nine breakout models averaged, on the 20 most traded coins
    "encoder": EncoderFilterStrategy(),         # the same, resized by a small Transformer encoder
    "llm_overseer": LLMOverseerStrategy(),      # the 10 most traded coins, resized weekly by five open-weight LLMs
}


def selected_strategies(saved: Optional[str]) -> list[str]:
    """The strategies chosen in the settings. Names of removed strategies may still be saved there: skip them."""
    return [key for key in (saved or "").split(",") if key in STRATEGY_REGISTRY]
