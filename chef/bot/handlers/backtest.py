"""/backtest, /paper and /performance."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from chef.backtest import Params, evaluate_split, paper, store
from chef.bot import texts, ui
from chef.bot.state import get_state
from chef.bot.users import current_user_id
from chef.db import repo
from chef.market import MarketError
from chef.risk import store as risk_store

logger = logging.getLogger(__name__)

DEFAULT_SYMBOL = "BTCUSDT"
CANDLE_LIMIT = 1000


async def backtest_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    if state.backtest is None or state.market is None:
        await update.effective_message.reply_text(
            texts.market_unavailable("موتور بک‌تست پیکربندی نشده است")
        )
        return

    raw_symbol = (context.args[0] if context.args else DEFAULT_SYMBOL).upper()
    symbol = raw_symbol if raw_symbol.endswith("USDT") else f"{raw_symbol}USDT"
    interval = context.args[1] if len(context.args) > 1 else "1h"
    params = Params(
        fee_pct=state.settings.risk_fee_pct, slippage_pct=state.settings.risk_slippage_pct
    )
    try:
        candles = await state.market.candles(symbol, interval, limit=CANDLE_LIMIT)
    except MarketError as exc:
        await update.effective_message.reply_text(texts.market_unavailable(str(exc)))
        return

    if len(candles) < state.settings.backtest_min_candles:
        await update.effective_message.reply_text(
            f"کندل بسته کافی نیست ({len(candles)})؛ حداقل {state.settings.backtest_min_candles} لازم است."
        )
        return

    trades = state.backtest.run(candles, params=params)
    in_sample, out_sample, notes = evaluate_split(
        trades,
        fraction=state.settings.backtest_is_fraction,
        min_trades=state.settings.backtest_min_trades,
    )
    status = "ENABLED"
    if out_sample.trades and (out_sample.net_r or 0) <= 0:
        status = "DISABLED"
        notes.append("استراتژی در نمونه بیرون‌زمانی زیان‌ده بود و برای نسخه عملیاتی غیرفعال شد")

    now_ms = candles[-1].close_time_ms
    async with state.session_factory() as session:
        run_id = await store.insert_run(
            session,
            symbol=symbol,
            interval=interval,
            version=params.version,
            params={
                "stop_atr": params.stop_atr,
                "reward_r": params.reward_r,
                "timeout_bars": params.timeout_bars,
                "fee_pct": params.fee_pct,
                "slippage_pct": params.slippage_pct,
            },
            in_sample=in_sample,
            out_sample=out_sample,
            notes=notes,
            status=status,
            created_at_ms=now_ms,
        )
        await store.insert_trades(session, run_id, symbol, trades)
        await session.commit()

    await update.effective_message.reply_text(
        texts.backtest_text(
            symbol=symbol,
            interval=interval,
            params=params,
            in_sample=in_sample,
            out_sample=out_sample,
            notes=notes,
            status=status,
            candles=len(candles),
        )
    )


async def paper_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    if state.market is None:
        await update.effective_message.reply_text(
            texts.market_unavailable("موتور بازار پیکربندی نشده است")
        )
        return
    user_id = await current_user_id(state, update, context)
    telegram_id = update.effective_user.id

    async with state.session_factory() as session:
        positions = await risk_store.open_positions(session, telegram_id)
    if not positions:
        await update.effective_message.reply_text("پوزیشن پیپر بازی برای پیگیری وجود ندارد.")
        return

    candles_by_symbol: dict[str, list] = {}
    now_ms: int | None = None
    for symbol in {str(position["symbol"]) for position in positions}:
        try:
            candles_by_symbol[symbol] = await state.market.candles(symbol, "15m", limit=CANDLE_LIMIT)
        except MarketError as exc:
            await update.effective_message.reply_text(texts.market_unavailable(str(exc)))
            return
    latest = await state.market.snapshot(str(positions[0]["symbol"]))
    now_ms = latest.fetched_at_ms

    async with state.session_factory() as session:
        closed = await paper.close_positions(
            session,
            positions,
            candles_by_symbol,
            now_ms=now_ms,
            timeout_ms=int(state.settings.paper_timeout_hours * 3_600_000),
        )
        await session.commit()
        stats = await paper.performance(session, telegram_id)

    await update.effective_message.reply_text(
        texts.paper_text(closed) + "\n\n" + texts.performance_text(stats),
        reply_markup=ui.menu(),
    )


async def performance_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    if state.market is None:
        await update.effective_message.reply_text(
            texts.market_unavailable("دیتابیس در دسترس نیست")
        )
        return
    telegram_id = update.effective_user.id
    async with state.session_factory() as session:
        stats = await paper.performance(session, telegram_id)
    await update.effective_message.reply_text(
        texts.performance_text(stats), reply_markup=ui.menu()
    )


def register(application: Application) -> None:
    application.add_handler(CommandHandler("backtest", backtest_command))
    application.add_handler(CommandHandler("paper", paper_command))
    application.add_handler(CommandHandler("performance", performance_command))
