"""The dashboard's requests, except the login itself (api/auth_routes.py). All of them need a login."""
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import case, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import rate_limit, require_auth
from engine.backtester import BacktestConfig, backtest_manager
from engine.strategies.registry import STRATEGY_REGISTRY, selected_strategies
from engine.trading_engine import StartRefused, trading_engine
from models.database import BotSettings, PausedStrategy, TradeRecord, get_db_session, get_settings
from models.schemas import BacktestRequestSchema, BotSettingsSchema, TradeRecordSchema

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(require_auth)])

SessionDep = Annotated[AsyncSession, Depends(get_db_session)]
MAX_ACTIVE_BACKTESTS = 2


@router.get("/overview")
async def get_overview():
    """The account, the open positions and the prices. The dashboard asks for them every second."""
    if not trading_engine.account_loaded:
        raise HTTPException(503, "The saved account could not be read. The server tries again every minute.")
    return trading_engine.overview()


# ── Start, stop and sell ────────────────────────────────────────────────

@router.post("/bot/start")
async def start_bot(request: Request):
    rate_limit(request, max_calls=5, window_secs=60)
    try:
        await trading_engine.start()
    except StartRefused as refused:
        raise HTTPException(400, str(refused)) from None
    except Exception as exc:
        logger.exception("Start failed")
        raise HTTPException(503, "The bot did not start, because the saved account could not be read or written. "
                                 "Nothing was bought. Try again in a minute.") from exc
    return {"message": "Bot started"}


@router.post("/bot/stop")
async def stop_bot(request: Request):
    """Sells everything. `unsold` are the coins that could not be sold."""
    rate_limit(request, max_calls=5, window_secs=60)
    return {"message": "Bot stopped", "unsold": await trading_engine.stop()}


@router.post("/bot/reset-drawdown")
async def reset_drawdown(request: Request):
    """Allow buying again after the drawdown limit was reached."""
    rate_limit(request, max_calls=5, window_secs=60)
    if not trading_engine.risk_manager.circuit_breaker_active:
        raise HTTPException(400, "The drawdown limit is not active")
    await trading_engine.reset_drawdown()
    return {"message": "The bot may buy again"}


async def _sell_by_hand(symbols: list[str]) -> dict:
    unsold = await trading_engine.sell_by_hand(symbols)
    if unsold:
        raise HTTPException(502, f"Could not sell {', '.join(unsold)}. Please try again.")
    return {"message": "Sold"}


@router.post("/positions/close")
async def close_position(request: Request, symbol: Annotated[str, Query(max_length=20)]):
    rate_limit(request, max_calls=20, window_secs=60)
    if symbol not in trading_engine.active_positions:
        raise HTTPException(404, "The bot does not hold this coin")
    return await _sell_by_hand([symbol])


@router.post("/positions/close-all")
async def close_all_positions(request: Request):
    rate_limit(request, max_calls=5, window_secs=60)
    return await _sell_by_hand(list(trading_engine.active_positions))


# ── Settings ────────────────────────────────────────────────────────────

def _settings(row: BotSettings) -> dict:
    return {
        "paper_trading_enabled": row.paper_trading_enabled,
        "paper_balance": row.paper_balance,
        "max_drawdown_percent": row.max_drawdown_percent,
        "active_strategies": selected_strategies(row.active_strategies),
    }


@router.get("/settings")
async def read_settings(session: SessionDep):
    return _settings(await get_settings(session))


@router.put("/settings")
async def save_settings(request: Request, new: BotSettingsSchema, session: SessionDep):
    rate_limit(request, max_calls=10, window_secs=60)
    problem = None if new.paper_trading_enabled else trading_engine.real_trading_problem()
    if problem:
        raise HTTPException(400, problem)
    row = await get_settings(session)
    row.paper_trading_enabled = new.paper_trading_enabled
    row.max_drawdown_percent = new.max_drawdown_percent
    row.active_strategies = ",".join(new.active_strategies)
    if new.paper_balance is not None:
        row.paper_balance = new.paper_balance
    await session.commit()
    mode_in_use = await trading_engine.settings_changed()
    if new.paper_balance is not None and trading_engine.paper_trading:
        await trading_engine.set_paper_balance(new.paper_balance)
    return {**_settings(row), "mode_waits_for_start": not mode_in_use}


# ── Trades and results ──────────────────────────────────────────────────

def _matching(query, symbol: Optional[str], status: Optional[str]):
    if symbol:
        query = query.where(TradeRecord.symbol.contains(symbol.strip().upper(), autoescape=True))
    if status:
        query = query.where(TradeRecord.status == status)
    return query


SymbolQuery = Annotated[Optional[str], Query(max_length=20)]
StatusQuery = Annotated[Optional[Literal["open", "closed"]], Query()]


@router.get("/trades")
async def get_trades(session: SessionDep, symbol: SymbolQuery = None, status: StatusQuery = None,
                     limit: Annotated[int, Query(ge=1, le=500)] = 50,
                     offset: Annotated[int, Query(ge=0, le=10_000_000)] = 0) -> list[TradeRecordSchema]:
    """The latest purchase or sale first."""
    query = _matching(select(TradeRecord), symbol, status).order_by(
        func.coalesce(TradeRecord.closed_at, TradeRecord.opened_at).desc(), TradeRecord.id.desc())
    return (await session.scalars(query.offset(offset).limit(limit))).all()


@router.get("/trades/count")
async def get_trade_count(session: SessionDep, symbol: SymbolQuery = None, status: StatusQuery = None):
    return {"count": await session.scalar(_matching(select(func.count(TradeRecord.id)), symbol, status))}


def _closed_trades() -> tuple:
    """Of the mode in use: virtual and real results are never mixed."""
    return TradeRecord.status == "closed", TradeRecord.is_paper_trade == trading_engine.paper_trading


def _today() -> datetime:
    return datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


@router.get("/analytics/summary")
async def get_summary(session: SessionDep):
    """Results of the closed trades."""
    result, today = TradeRecord.profit_loss, _today()

    def total(condition):
        return func.coalesce(func.sum(case((condition, result))), 0.0)
    trades, wins, gains, losses, this_day, this_week = (await session.execute(select(
        func.count(), func.count(case((result > 0, 1))), total(result > 0), total(result <= 0),
        total(TradeRecord.closed_at >= today), total(TradeRecord.closed_at >= today - timedelta(days=6)),
    ).where(*_closed_trades()))).one()
    return {
        "closed_trades": trades,
        "wins": wins,
        "losses": trades - wins,
        "win_rate": round(wins / trades * 100, 1) if trades else None,
        "profit_factor": round(gains / -losses, 2) if losses else None,         # undefined without a loss
        "realized_today": round(this_day, 2),
        "realized_7_days": round(this_week, 2),
    }


@router.get("/analytics/pnl-chart")
async def get_pnl_chart(session: SessionDep, days: Annotated[int, Query(ge=1, le=3650)] = 30):
    """The result of the closed trades per day (UTC), and their running total. Starts at 0, on the day before
    the first closed trade."""
    closed_on = func.date(TradeRecord.closed_at)
    rows = await session.execute(
        select(closed_on, func.sum(TradeRecord.profit_loss)).where(*_closed_trades()).group_by(closed_on))
    results = {date.fromisoformat(str(day)): result for day, result in rows}
    if not results:
        return []
    today = _today().date()
    day = max(min(results) - timedelta(days=1), today - timedelta(days=days - 1))
    total, chart = sum(result for earlier, result in results.items() if earlier < day), []
    while day <= today:
        total += results.get(day, 0.0)
        chart.append({"date": str(day), "pnl": round(results.get(day, 0.0), 2), "cumulative_pnl": round(total, 2)})
        day += timedelta(days=1)
    return chart


@router.get("/analytics/strategy-performance")
async def get_strategy_performance(session: SessionDep):
    """Results of the closed trades by strategy. Strategies that traded together share one row, because
    their result cannot be divided between them."""
    wins = func.count(case((TradeRecord.profit_loss > 0, 1)))
    rows = await session.execute(
        select(TradeRecord.strategy, func.count(), wins, func.sum(TradeRecord.profit_loss))
        .where(*_closed_trades()).group_by(TradeRecord.strategy).order_by(func.sum(TradeRecord.profit_loss).desc()))
    return [{"strategy": name, "total_trades": trades, "wins": won, "losses": trades - won,
             "win_rate": round(won / trades * 100, 1), "total_pnl": round(result, 2)} for name, trades, won, result in rows]


# ── Strategies ──────────────────────────────────────────────────────────

@router.get("/strategies")
async def get_strategies(session: SessionDep):
    selected = _settings(await get_settings(session))["active_strategies"]
    return [{
        "id": key,
        "name": strategy.name,
        "enabled": strategy.enabled,
        "selected": key in selected,                # only strategies selected in the settings trade
        # The coins it can hold. With picks_top it chooses that many of them, by trading volume
        "coins": [s.split("/")[0] for s in strategy.symbols],
        "picks_top": strategy.top_n,
    } for key, strategy in STRATEGY_REGISTRY.items()]


@router.get("/strategies/plan")
async def get_plan():
    """The latest target sizes, and the LLMs' latest weekly view."""
    return {**trading_engine.portfolio_plan, "llm": STRATEGY_REGISTRY["llm_overseer"].latest_decision()}


@router.patch("/strategies/{strategy_id}/toggle")
async def toggle_strategy(request: Request, strategy_id: str, session: SessionDep):
    """Pause a strategy, or let it trade again."""
    rate_limit(request, max_calls=20, window_secs=60)
    strategy = STRATEGY_REGISTRY.get(strategy_id)
    if strategy is None:
        raise HTTPException(404, "There is no such strategy")
    enabled = not strategy.enabled
    if enabled:
        await session.execute(delete(PausedStrategy).where(PausedStrategy.id == strategy_id))
    else:
        await session.merge(PausedStrategy(id=strategy_id))
    await session.commit()
    strategy.enabled = enabled                      # only once it is saved
    return {"strategy_id": strategy_id, "enabled": enabled}


# ── Backtesting Lab ─────────────────────────────────────────────────────

def _find_job(job_id: str) -> dict:
    job = backtest_manager.jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "This test is no longer on the server")
    return job


@router.post("/backtest/run")
async def run_backtest(request: Request, wanted: BacktestRequestSchema, session: SessionDep):
    rate_limit(request, max_calls=5, window_secs=60)
    if backtest_manager.active_count() >= MAX_ACTIVE_BACKTESTS:
        raise HTTPException(429, "Two backtests are already running. Wait for one to finish.")
    limit = (await get_settings(session)).max_drawdown_percent
    return {"job_id": await backtest_manager.start(BacktestConfig(**wanted.model_dump(), max_drawdown_percent=limit))}


@router.get("/backtest/jobs")
async def get_backtest_jobs():
    """Without the results, which are large."""
    return backtest_manager.list_jobs()


@router.get("/backtest/jobs/{job_id}")
async def get_backtest_job(job_id: str):
    return _find_job(job_id)


@router.post("/backtest/apply/{job_id}")
async def apply_backtest(request: Request, job_id: str, session: SessionDep):
    """Trade with the best strategy of this test from now on."""
    rate_limit(request, max_calls=5, window_secs=60)
    job = _find_job(job_id)
    if job["status"] != "completed":
        raise HTTPException(400, "This test has no result")
    best = job["result"]["best"]
    strategies = [best] if best in STRATEGY_REGISTRY else job["config"]["strategies"]       # "combined": all of them
    (await get_settings(session)).active_strategies = ",".join(strategies)
    await session.commit()
    await trading_engine.settings_changed()
    return {"active_strategies": strategies}
