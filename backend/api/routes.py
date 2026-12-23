import logging
import os
from datetime import datetime, timedelta
from typing import Optional, Annotated
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import delete, select, func, desc, and_, Integer, case

from models.database import AsyncSessionLocal, get_db_session, BotSettings, PausedStrategy, TradeRecord
from models.schemas import ALLOWED_SYMBOLS, BacktestRequestSchema, BotSettingsSchema, TradeRecordSchema
from engine.trading_engine import trading_engine, STRATEGY_REGISTRY
from engine.candles import LIVE_SYMBOLS
from engine.backtester import BacktestConfig, BacktestJobManager
from api.auth import require_auth, rate_limit, validate_symbol, validate_status, validate_strategy_id

logger = logging.getLogger(__name__)
SESSION_ERR_MSG = "Session cannot be None"
router = APIRouter(dependencies=[Depends(require_auth)])

SessionDep = Annotated[AsyncSession, Depends(get_db_session)]


def _settings_row_to_dict(row: BotSettings) -> dict:
    return {
        "is_running": row.is_running,
        "paper_trading_enabled": row.paper_trading_enabled,
        "paper_balance": row.paper_balance,
        "max_portfolio_risk_percent": row.max_portfolio_risk_percent,
        "max_drawdown_percent": row.max_drawdown_percent,
        "default_stop_loss_percent": row.default_stop_loss_percent,
        "default_take_profit_percent": row.default_take_profit_percent,
        "max_concurrent_positions": row.max_concurrent_positions,
        # Old strategy ids (rsi, macd, ...) may linger in saved settings — drop them
        "active_strategies": [s for s in (row.active_strategies or "").split(",") if s in STRATEGY_REGISTRY],
        "active_symbols": [s for s in (row.active_symbols or "").split(",") if s in ALLOWED_SYMBOLS],
    }


async def _get_or_create_settings(session: AsyncSession) -> BotSettings:
    result = await session.execute(select(BotSettings).where(BotSettings.id == 1))
    settings = result.scalar_one_or_none()
    if settings is None:
        settings = BotSettings()
        session.add(settings)
        await session.commit()
        await session.refresh(settings)
    return settings


@router.get("/status")
async def get_bot_status(session: SessionDep):
    settings = await _get_or_create_settings(session)
    engine_status = trading_engine.get_status()
    return {
        **engine_status,
        # A changed mode applies from the next start: show what the running bot really does
        "paper_trading": trading_engine.paper_trading if trading_engine.is_running else settings.paper_trading_enabled,
    }


def _require_live_trading_allowed():
    """Real orders need PAPER_TRADING=false in .env, so a stolen login alone cannot start them."""
    if os.getenv("PAPER_TRADING", "true").strip().lower() not in ("false", "0", "no"):
        raise HTTPException(status_code=400, detail="Real trading is locked: set PAPER_TRADING=false in backend/.env")
    if trading_engine.exchange is None:
        raise HTTPException(status_code=400, detail="Real trading needs API_KEY and API_SECRET in backend/.env")


async def resume_after_restart():
    """Restore paused strategies, and go on trading if the bot was running (paper mode only)."""
    async with AsyncSessionLocal() as session:
        for row in (await session.execute(select(PausedStrategy))).scalars():
            if row.id in STRATEGY_REGISTRY:
                STRATEGY_REGISTRY[row.id].enabled = False
        settings = await _get_or_create_settings(session)
    if not settings.is_running:
        return
    if settings.paper_trading_enabled:
        logger.info("The bot was running before the restart: resuming")
        await trading_engine.start(_settings_row_to_dict(settings))
    else:
        logger.warning("The bot was trading real money before the restart. Press Start to resume.")


@router.get("/settings")
async def get_settings(session: SessionDep):
    settings = await _get_or_create_settings(session)
    settings_dict = _settings_row_to_dict(settings)
    # If bot is running in paper mode, show the actual in-memory balance (not stale DB value)
    # This reflects the real available cash after positions are opened
    if trading_engine.is_running and settings.paper_trading_enabled:
        settings_dict["paper_balance"] = trading_engine.paper_balance
    return settings_dict


@router.put("/settings")
async def update_settings(request: Request, payload: BotSettingsSchema, session: SessionDep):
    rate_limit(request, max_calls=10, window_secs=60)
    settings = await _get_or_create_settings(session)
    if not payload.paper_trading_enabled:
        _require_live_trading_allowed()
    settings.paper_trading_enabled = payload.paper_trading_enabled
    if payload.paper_balance is not None:
        settings.paper_balance = payload.paper_balance
    settings.max_portfolio_risk_percent = payload.max_portfolio_risk_percent
    settings.max_drawdown_percent = payload.max_drawdown_percent
    settings.default_stop_loss_percent = payload.default_stop_loss_percent
    settings.default_take_profit_percent = payload.default_take_profit_percent
    settings.max_concurrent_positions = payload.max_concurrent_positions
    settings.active_strategies = ",".join(payload.active_strategies)
    settings.active_symbols = ",".join(payload.active_symbols)
    from datetime import timezone
    settings.updated_at = datetime.now(timezone.utc)
    await session.commit()

    # The form sends a balance only if the user changed it. Trades may have moved the real
    # one since the page was opened, and saving another setting must not undo that.
    if trading_engine.paper_trading and payload.paper_balance is not None:
        trading_engine.paper_balance = payload.paper_balance
        # Reset peak portfolio value to current total portfolio value (balance + positions)
        # This ensures drawdown calculation is accurate immediately after balance change
        current_portfolio_value = trading_engine._compute_portfolio_value()
        trading_engine.risk_manager.peak_portfolio_value = current_portfolio_value

    # Hot-reload safe settings into the running engine (risk params, strategies, symbols)
    hot_reload_result = {}
    if trading_engine.is_running:
        hot_reload_result = trading_engine.apply_settings(_settings_row_to_dict(settings))

    return {
        "message": "Settings updated",
        "settings": _settings_row_to_dict(settings),
        **hot_reload_result,
    }


@router.post("/bot/start", responses={400: {"description": "Bot is already running"}})
async def start_bot(request: Request, session: SessionDep):
    rate_limit(request, max_calls=5, window_secs=60)
    if trading_engine.is_running:
        raise HTTPException(status_code=400, detail="Bot is already running")
    settings = await _get_or_create_settings(session)
    settings_dict = _settings_row_to_dict(settings)
    if not settings.paper_trading_enabled:
        _require_live_trading_allowed()
    if not await trading_engine.start(settings_dict):
        raise HTTPException(status_code=400, detail="Bot is already running")
    settings.is_running = True
    await session.commit()
    return {"message": "Bot started", "paper_trading": settings.paper_trading_enabled}


@router.post("/bot/stop")
async def stop_bot(request: Request, session: SessionDep):
    rate_limit(request, max_calls=5, window_secs=60)
    await trading_engine.stop()
    settings = await _get_or_create_settings(session)
    settings.is_running = False
    await session.commit()
    return {"message": "Bot stopped"}


@router.post("/bot/reset-drawdown", responses={400: {"description": "Bot is not running, risk manager not initialized, or circuit breaker not active"}})
async def reset_drawdown_circuit_breaker(request: Request):
    rate_limit(request, max_calls=5, window_secs=60)
    """
    Manual reset of drawdown circuit breaker.
    Performs High-Water Mark Reset: resets peak to current portfolio value,
    setting drawdown to 0% and allowing trading to resume.
    """
    if not trading_engine.is_running:
        raise HTTPException(status_code=400, detail="Bot is not running")
    
    if not trading_engine.risk_manager:
        raise HTTPException(status_code=400, detail="Risk manager not initialized")
    
    if not trading_engine.risk_manager.circuit_breaker_active:
        raise HTTPException(status_code=400, detail="Circuit breaker is not active")
    
    current_portfolio_value = trading_engine._compute_portfolio_value()
    old_peak = trading_engine.risk_manager.peak_portfolio_value
    current_drawdown = trading_engine.risk_manager.compute_current_drawdown_percent(current_portfolio_value)
    
    trading_engine.risk_manager.reset_circuit_breaker(current_portfolio_value)
    
    return {
        "message": "Circuit breaker reset successfully",
        "old_peak": round(old_peak, 2),
        "new_peak": round(current_portfolio_value, 2),
        "drawdown_before_reset": round(current_drawdown, 2),
        "drawdown_after_reset": 0.0,
    }


@router.get("/portfolio")
async def get_portfolio(session: SessionDep):
    stats = trading_engine.get_portfolio_stats()
    is_paper = trading_engine.paper_trading

    from datetime import timezone
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    week_ago = today - timedelta(days=7)

    # Aggregate counts and sums with DB-side SQL — avoids loading full table into RAM
    base = and_(TradeRecord.is_paper_trade == is_paper, TradeRecord.status == "closed")

    r_total = await session.execute(select(func.count(TradeRecord.id)).where(TradeRecord.is_paper_trade == is_paper))
    total_trades = r_total.scalar_one()

    r_wins = await session.execute(select(func.count(TradeRecord.id), func.sum(TradeRecord.profit_loss))
                                   .where(and_(base, TradeRecord.profit_loss > 0)))
    wins_row = r_wins.one()
    winning_count = wins_row[0] or 0
    total_wins = float(wins_row[1] or 0.0)

    r_loss = await session.execute(select(func.count(TradeRecord.id), func.sum(TradeRecord.profit_loss))
                                   .where(and_(base, TradeRecord.profit_loss <= 0)))
    loss_row = r_loss.one()
    losing_count = loss_row[0] or 0
    total_losses = abs(float(loss_row[1] or 0.0))

    r_closed = await session.execute(select(func.count(TradeRecord.id)).where(base))
    closed_count = r_closed.scalar_one() or 0

    win_rate = (winning_count / closed_count * 100) if closed_count else 0.0

    r_daily = await session.execute(select(func.coalesce(func.sum(TradeRecord.profit_loss), 0.0))
                                    .where(and_(base, TradeRecord.closed_at >= today)))
    daily_pnl = float(r_daily.scalar_one())

    r_weekly = await session.execute(select(func.coalesce(func.sum(TradeRecord.profit_loss), 0.0))
                                     .where(and_(base, TradeRecord.closed_at >= week_ago)))
    weekly_pnl = float(r_weekly.scalar_one())

    # Max drawdown — fetch most recent 1000 trades (desc), reverse for chronological order
    r_dd = await session.execute(
        select(TradeRecord.profit_loss, TradeRecord.closed_at)
        .where(base).order_by(desc(TradeRecord.closed_at)).limit(1000)
    )
    dd_rows = list(reversed(r_dd.all()))
    max_drawdown = 0.0
    running_peak = 0.0
    running_pnl = 0.0
    for pnl_val, _ in dd_rows:
        running_pnl += pnl_val or 0
        if running_pnl > running_peak:
            running_peak = running_pnl
        dd = running_peak - running_pnl
        if dd > max_drawdown:
            max_drawdown = dd

    return {
        **stats,
        "total_trades": total_trades,
        "winning_trades": winning_count,
        "losing_trades": losing_count,
        "win_rate": round(win_rate, 2),
        "profit_factor": round(total_wins / total_losses, 2) if total_losses > 0 else None,    # undefined without a loss
        "max_drawdown": round(max_drawdown, 2),
        "daily_pnl": round(daily_pnl, 2),
        "weekly_pnl": round(weekly_pnl, 2),
    }


@router.get("/positions")
async def get_active_positions():
    return trading_engine.get_active_positions()


@router.post("/positions/close")
async def close_position_manually(request: Request, symbol: Annotated[str, Query()]):
    """Manually close an open position at current market price"""
    rate_limit(request, max_calls=20, window_secs=60)
    symbol = validate_symbol(symbol)
    await trading_engine.close_position_by_symbol(symbol, reason="manual_close")
    return {"message": f"Position {symbol} closed successfully"}


@router.get("/trades")
async def get_trade_history(
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    symbol: Annotated[Optional[str], Query(max_length=20)] = None,
    status: Annotated[Optional[str], Query()] = None,
    session: SessionDep = None,
):
    if session is None:
        raise ValueError(SESSION_ERR_MSG)
    status = validate_status(status)
    query = select(TradeRecord).order_by(desc(TradeRecord.opened_at))
    if symbol:
        safe_sym = symbol.upper().strip()[:20]
        query = query.where(TradeRecord.symbol.ilike(f"%{safe_sym}%"))
    if status:
        query = query.where(TradeRecord.status == status)
    query = query.offset(offset).limit(limit)
    result = await session.execute(query)
    trades = result.scalars().all()
    return [TradeRecordSchema.model_validate(t) for t in trades]


@router.get("/trades/count")
async def get_trade_count(
    symbol: Annotated[Optional[str], Query(max_length=20)] = None,
    status: Annotated[Optional[str], Query()] = None,
    session: SessionDep = None,
):
    if session is None:
        raise ValueError(SESSION_ERR_MSG)
    status = validate_status(status)
    query = select(func.count(TradeRecord.id))
    if symbol:
        safe_sym = symbol.upper().strip()[:20]
        query = query.where(TradeRecord.symbol.ilike(f"%{safe_sym}%"))
    if status:
        query = query.where(TradeRecord.status == status)
    result = await session.execute(query)
    return {"count": result.scalar_one()}


@router.get("/market/prices")
async def get_market_prices():
    return trading_engine.market_prices


@router.get("/signals/recent")
async def get_recent_signals():
    return trading_engine.recent_signals[:20]


@router.get("/strategies")
async def get_strategies(session: SessionDep):
    selected = _settings_row_to_dict(await _get_or_create_settings(session))["active_strategies"]
    strategy_info = []
    for key, strategy in STRATEGY_REGISTRY.items():
        strategy_info.append({
            "id": key,
            "name": strategy.name,
            "enabled": strategy.enabled,
            "selected": key in selected,    # only strategies selected in Settings trade
            # The coins it can trade; with picks_top it chooses that many of them, by trading volume
            "coins": [s.split("/")[0] for s in getattr(strategy, "symbols", LIVE_SYMBOLS)],
            "picks_top": getattr(strategy, "top_n", None),
        })
    return strategy_info


@router.get("/strategies/plan")
async def get_portfolio_plan():
    """Latest target weights of the portfolio strategies and the LLM's weekly view."""
    plan = {k: v for k, v in trading_engine.portfolio_plan.items() if k != "key"}
    return {**plan, "llm": STRATEGY_REGISTRY["llm_overseer"].latest_decision()}


@router.patch("/strategies/{strategy_id}/toggle", responses={404: {"description": "Strategy not found"}})
async def toggle_strategy(request: Request, strategy_id: str, session: SessionDep):
    rate_limit(request, max_calls=20, window_secs=60)
    validate_strategy_id(strategy_id)
    strategy = STRATEGY_REGISTRY.get(strategy_id)
    if strategy is None:
        raise HTTPException(status_code=404, detail=f"Strategy '{strategy_id}' not found")
    new_state = not strategy.enabled
    strategy.enabled = new_state
    if new_state:
        await session.execute(delete(PausedStrategy).where(PausedStrategy.id == strategy_id))
    else:
        await session.merge(PausedStrategy(id=strategy_id))
    await session.commit()
    return {"strategy_id": strategy_id, "enabled": new_state}


@router.get("/analytics/pnl-chart")
async def get_pnl_chart_data(
    days: Annotated[int, Query(ge=1, le=365)] = 30,
    session: SessionDep = None,
):
    if session is None:
        raise ValueError(SESSION_ERR_MSG)
    from datetime import timezone
    since = datetime.now(timezone.utc) - timedelta(days=days)
    is_paper = trading_engine.paper_trading
    base_filter = and_(TradeRecord.status == "closed", TradeRecord.is_paper_trade == is_paper)
    # Bug #6: Fetch historical PnL before the window as equity baseline so chart
    # continues from the correct watermark instead of always restarting at 0
    baseline_result = await session.execute(
        select(func.coalesce(func.sum(TradeRecord.profit_loss), 0.0))
        .where(and_(base_filter, TradeRecord.closed_at < since))
    )
    cumulative_pnl = float(baseline_result.scalar_one())
    result = await session.execute(
        select(TradeRecord)
        .where(base_filter)
        .where(TradeRecord.closed_at >= since)
        .order_by(TradeRecord.closed_at)
    )
    trades = result.scalars().all()
    chart_data = []
    for trade in trades:
        cumulative_pnl += trade.profit_loss or 0
        chart_data.append({
            "date": trade.closed_at.strftime("%Y-%m-%d %H:%M") if trade.closed_at else "",
            "pnl": round(trade.profit_loss or 0, 2),
            "cumulative_pnl": round(cumulative_pnl, 2),
            "symbol": trade.symbol,
            "strategy": trade.strategy,
        })
    return chart_data


@router.get("/analytics/live-performance")
async def get_live_performance():
    """Rolling Sharpe ratio, Kelly fraction, and dynamic weight per strategy — live from the engine."""
    return trading_engine.get_performance_summary()


@router.get("/analytics/strategy-performance")
async def get_strategy_performance(session: SessionDep):
    is_paper = trading_engine.paper_trading
    # Fetch raw joined labels — split on " + " and credit each base strategy individually
    rows = await session.execute(
        select(
            TradeRecord.strategy,
            TradeRecord.profit_loss,
        )
        .where(and_(TradeRecord.status == "closed", TradeRecord.is_paper_trade == is_paper))
    )
    perf: dict[str, dict] = {}
    for strategy_label, pnl in rows.all():
        for base_strategy in (strategy_label or "unknown").split(" + "):
            base_strategy = base_strategy.strip()
            if base_strategy not in perf:
                perf[base_strategy] = {"total": 0, "wins": 0, "total_pnl": 0.0}
            perf[base_strategy]["total"] += 1
            perf[base_strategy]["total_pnl"] += pnl or 0.0
            if (pnl or 0.0) > 0:
                perf[base_strategy]["wins"] += 1
    result_list = []
    for strategy_name, stats in perf.items():
        total = stats["total"]
        wins = stats["wins"]
        result_list.append({
            "strategy": strategy_name,
            "total_trades": total,
            "wins": wins,
            "losses": total - wins,
            "win_rate": round(wins / total * 100, 1) if total > 0 else 0,
            "total_pnl": round(stats["total_pnl"], 2),
        })
    return result_list


# ── Backtesting ─────────────────────────────────────────────────────────
backtest_manager = BacktestJobManager(STRATEGY_REGISTRY)
MAX_ACTIVE_BACKTESTS = 2


@router.post("/backtest/run", responses={400: {"description": "Invalid strategies or mode"}})
async def run_backtest(request: Request, payload: BacktestRequestSchema):
    """
    Launch a backtest job in the background.
    mode: 'solo' (selected strategies run together) or
          'compare' (each strategy alone, plus combined, ranked by return).
    """
    rate_limit(request, max_calls=5, window_secs=60)
    symbols = [validate_symbol(s) for s in payload.symbols]
    strategies = [s for s in payload.strategies or STRATEGY_REGISTRY if s in STRATEGY_REGISTRY]
    if not strategies:
        raise HTTPException(status_code=400, detail="No valid strategies selected")
    if backtest_manager.active_count() >= MAX_ACTIVE_BACKTESTS:
        raise HTTPException(status_code=429, detail="Two backtests are already running. Wait for one to finish.")
    config = BacktestConfig(**{**payload.model_dump(), "symbols": symbols, "strategies": strategies})
    job_id = await backtest_manager.start(config)
    return {"job_id": job_id, "message": "Backtest started"}


@router.get("/backtest/jobs")
async def list_backtest_jobs():
    """All backtest jobs (without heavy result payloads)."""
    return backtest_manager.list_jobs()


@router.get("/backtest/jobs/{job_id}", responses={404: {"description": "Job not found"}})
async def get_backtest_job(job_id: str):
    """Full job detail including results when completed."""
    job = backtest_manager.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@router.post("/backtest/apply/{job_id}", responses={404: {"description": "Job not found"}, 400: {"description": "Job not completed"}})
async def apply_backtest_winner(request: Request, job_id: str, session: SessionDep):
    """
    Apply the best-performing configuration from a 'compare' backtest to the
    live/paper settings: enables the winning strategy set for paper trading.
    """
    rate_limit(request, max_calls=5, window_secs=60)
    job = backtest_manager.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job["status"] != "completed" or not job.get("result"):
        raise HTTPException(status_code=400, detail="Job not completed")
    result = job["result"]
    if result.get("mode") == "compare":
        best = result.get("best")
        if best == "combined" or best not in STRATEGY_REGISTRY:
            winning_strategies = job["config"]["strategies"]
        else:
            winning_strategies = [best]
    else:
        winning_strategies = job["config"]["strategies"]
    settings = await _get_or_create_settings(session)
    settings.active_strategies = ",".join(winning_strategies)
    await session.commit()
    hot_reload = {}
    if trading_engine.is_running:
        hot_reload = trading_engine.apply_settings(_settings_row_to_dict(settings))
    return {
        "message": f"Applied strategies: {', '.join(winning_strategies)}",
        "active_strategies": winning_strategies,
        **hot_reload,
    }
