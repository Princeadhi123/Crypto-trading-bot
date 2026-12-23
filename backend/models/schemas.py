from pydantic import BaseModel, Field, field_serializer, field_validator
from typing import List, Literal, Optional
from datetime import datetime

_ALLOWED_STRATEGIES = frozenset({"btc_trend", "trend_mix", "donchian", "encoder", "llm_overseer"})
ALLOWED_SYMBOLS = frozenset(f"{coin}/USDT" for coin in (
    "BTC", "ETH", "BNB", "SOL", "XRP", "DOGE", "ADA", "AVAX", "LINK", "LTC", "DOT", "POL",
))


class TradeRecordSchema(BaseModel):
    id: int
    symbol: str
    side: str
    strategy: str
    entry_price: float
    exit_price: Optional[float] = None
    quantity: float
    profit_loss: Optional[float] = None
    profit_loss_percent: Optional[float] = None
    stop_loss_price: Optional[float] = None
    take_profit_price: Optional[float] = None
    status: str
    is_paper_trade: bool
    opened_at: datetime
    closed_at: Optional[datetime] = None
    notes: Optional[str] = None
    exit_reason: Optional[str] = None

    @field_serializer('opened_at', 'closed_at')
    def serialize_dt(self, dt: Optional[datetime], _info):
        """Serialize datetime as UTC ISO format with 'Z' suffix for proper timezone handling in frontend"""
        if dt is None:
            return None
        return dt.strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'

    class Config:
        from_attributes = True


class BotSettingsSchema(BaseModel):
    is_running: bool = False
    paper_trading_enabled: bool = True
    paper_balance: Optional[float] = Field(default=None, ge=1.0, le=10_000_000.0)    # None: leave it as it is
    max_portfolio_risk_percent: float = Field(default=2.0, ge=0.1, le=10.0)
    max_drawdown_percent: float = Field(default=10.0, ge=1.0, le=50.0)
    default_stop_loss_percent: float = Field(default=2.0, ge=0.5, le=20.0)
    default_take_profit_percent: float = Field(default=4.0, ge=1.0, le=50.0)
    max_concurrent_positions: int = Field(default=5, ge=1, le=20)
    active_strategies: List[str] = ["btc_trend"]
    active_symbols: List[str] = ["BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT", "XRP/USDT", "DOGE/USDT"]

    @field_validator("active_strategies")
    @classmethod
    def validate_strategies(cls, v: List[str]) -> List[str]:
        invalid = [s for s in v if s not in _ALLOWED_STRATEGIES]
        if invalid:
            raise ValueError(f"Unknown strategies: {invalid}. Allowed: {sorted(_ALLOWED_STRATEGIES)}")
        return v

    @field_validator("active_symbols")
    @classmethod
    def validate_symbols(cls, v: List[str]) -> List[str]:
        invalid = [s for s in v if s not in ALLOWED_SYMBOLS]
        if invalid:
            raise ValueError(f"Unknown symbols: {invalid}. Allowed: {sorted(ALLOWED_SYMBOLS)}")
        return v


class BacktestRequestSchema(BaseModel):
    symbols: List[str] = Field(default=["BTC/USDT", "ETH/USDT"], min_length=1, max_length=20)
    strategies: List[str] = Field(default=[], max_length=10)          # empty: all
    mode: Literal["solo", "compare"] = "solo"
    # The strategies' averages and breakouts are defined on daily candles
    timeframe: Literal["1d"] = "1d"
    days: int = Field(default=30, ge=1, le=8000)                      # more than Bitcoin's first market price (July 2010) needs
    initial_balance: float = Field(default=10_000.0, ge=10, le=1e9)
    risk_per_trade_pct: float = Field(default=1.0, gt=0, le=100)
    fee_rate: float = Field(default=0.001, ge=0, le=0.05)
    slippage_bps: float = Field(default=5.0, ge=0, le=500)
    max_positions: int = Field(default=5, ge=1, le=50)


class PortfolioStatsSchema(BaseModel):
    total_balance: float
    available_balance: float
    total_equity: float
    unrealized_pnl: float
    realized_pnl: float
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    profit_factor: Optional[float] = None
    max_drawdown: float
    current_drawdown: float
    daily_pnl: float
    weekly_pnl: float


class ActivePositionSchema(BaseModel):
    symbol: str
    side: str
    strategy: str
    entry_price: float
    current_price: float
    quantity: float
    unrealized_pnl: float
    unrealized_pnl_percent: float
    stop_loss_price: float
    take_profit_price: float
    opened_at: datetime
    trade_id: int

    @field_serializer('opened_at')
    def serialize_dt(self, dt: Optional[datetime], _info):
        """Serialize datetime as UTC ISO format with 'Z' suffix for proper timezone handling in frontend"""
        if dt is None:
            return None
        return dt.strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'


class MarketDataSchema(BaseModel):
    symbol: str
    price: float
    change_24h: float
    change_24h_percent: float
    volume_24h: float
    high_24h: float
    low_24h: float


class SignalSchema(BaseModel):
    symbol: str
    strategy: str
    signal_type: str
    strength: float
    price: float
    timestamp: datetime
    details: dict

    @field_serializer('timestamp')
    def serialize_dt(self, dt: Optional[datetime], _info):
        """Serialize datetime as UTC ISO format with 'Z' suffix for proper timezone handling in frontend"""
        if dt is None:
            return None
        return dt.strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'


class BotStatusSchema(BaseModel):
    is_running: bool
    paper_trading: bool
    active_positions: int
    total_signals_today: int
    trades_today: int
    uptime_seconds: float
    last_tick: Optional[datetime] = None

    @field_serializer('last_tick')
    def serialize_dt(self, dt: Optional[datetime], _info):
        """Serialize datetime as UTC ISO format with 'Z' suffix for proper timezone handling in frontend"""
        if dt is None:
            return None
        return dt.strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'
