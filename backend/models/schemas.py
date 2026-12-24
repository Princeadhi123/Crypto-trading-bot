"""What the API accepts and returns."""
from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, PlainSerializer

from engine.strategies.registry import STRATEGY_REGISTRY

# Stored in UTC without a time zone, so the answer has to say it
UtcTime = Annotated[datetime, PlainSerializer(lambda time: time.isoformat(timespec="milliseconds") + "Z")]


def _known(ids: list[str]) -> list[str]:
    if not set(ids) <= set(STRATEGY_REGISTRY):
        raise ValueError(f"the known strategies are {', '.join(STRATEGY_REGISTRY)}")
    return list(dict.fromkeys(ids))


StrategyIds = Annotated[list[str], Field(min_length=1, max_length=50), AfterValidator(_known)]


class TradeRecordSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    symbol: str
    side: str
    strategy: str
    entry_price: float
    exit_price: Optional[float]
    quantity: float
    profit_loss: Optional[float]
    profit_loss_percent: Optional[float]
    stop_loss_price: Optional[float]
    status: str
    is_paper_trade: bool
    opened_at: UtcTime
    closed_at: Optional[UtcTime]
    exit_reason: Optional[str]


class BotSettingsSchema(BaseModel):
    paper_trading_enabled: bool
    paper_balance: Optional[float] = Field(default=None, ge=1, le=10_000_000, allow_inf_nan=False)    # None: leave it as it is
    max_drawdown_percent: float = Field(ge=1, le=50, allow_inf_nan=False)
    active_strategies: StrategyIds


class BacktestRequestSchema(BaseModel):
    strategies: StrategyIds
    symbols: list[Literal["BTC/USDT", "ETH/USDT"]] = Field(             # only for BTC+ETH Trend
        default=["BTC/USDT", "ETH/USDT"], min_length=1, max_length=2)
    mode: Literal["solo", "compare"] = "solo"
    days: int = Field(default=1825, ge=1, le=8000)                      # Bitcoin's first market price is from July 2010
    initial_balance: float = Field(default=10_000, ge=10, le=1e9, allow_inf_nan=False)
    fee_rate: float = Field(default=0.001, ge=0, le=0.05, allow_inf_nan=False)
    slippage_bps: float = Field(default=5, ge=0, le=500, allow_inf_nan=False)
