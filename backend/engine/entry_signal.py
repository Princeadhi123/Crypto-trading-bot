from dataclasses import dataclass, field
from datetime import datetime

from engine.strategies.base_strategy import TradingSignal
from engine.regime_detector import MarketRegime


@dataclass
class EntrySignal:
    """A strategy's request to open a position, passed through risk sizing and
    order execution by the trading engine."""
    symbol: str
    direction: str               # "BUY" (strategies are long-only on spot)
    composite_confidence: float  # 0.0 to 1.0
    agreeing_strategies: list[str]
    disagreeing_strategies: list[str]
    weighted_entry_price: float
    suggested_stop_loss: float
    suggested_take_profit: float
    regime: MarketRegime
    regime_boost: float = 1.0
    timestamp: datetime = field(default_factory=datetime.utcnow)
    raw_signals: list[TradingSignal] = field(default_factory=list)

    @property
    def final_confidence(self) -> float:
        return min(self.composite_confidence * self.regime_boost, 1.0)
