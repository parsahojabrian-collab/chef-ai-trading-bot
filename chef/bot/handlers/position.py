"""/position: size the latest signal by the account risk, or refuse it."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from chef.bot import texts, ui
from chef.bot.state import get_state
from chef.bot.users import current_user_id
from chef.db import repo
from chef.market import MarketError
from chef.signal_engine import store as signal_store

logger = logging.getLogger(__name__)

DEFAULT_SYMBOL = "BTCUSDT"


async def position_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    if state.risk is None or state.market is None:
        await update.effective_message.reply_text(
            texts.market_unavailable("موتور ریسک پیکربندی نشده است")
        )
        return

    symbol = (context.args[0] if context.args else DEFAULT_SYMBOL).upper()
    if not symbol.endswith("USDT"):
        symbol = f"{symbol}USDT"
    user_id = await current_user_id(state, update, context)

    async with state.session_factory() as session:
        values = await repo.get_settings(session, user_id)
        signal = await signal_store.latest_signal(session, symbol=symbol)

    if signal is None:
        await update.effective_message.reply_text(
            f"ارزیابی‌ای برای {symbol} ثبت نشده؛ اول /signal {symbol} را بزن."
        )
        return
    if str(signal["status"]) == "NO TRADE":
        await update.effective_message.reply_text(texts.position_no_trade(symbol))
        return
    if str(signal["status"]) not in {"WAIT", "ACTIVE"}:
        await update.effective_message.reply_text(texts.position_no_trade(symbol))
        return

    try:
        info = await state.market.symbol_info(symbol)
        now_ms = state.market.status()["last_ok_ms"] or signal["created_at_ms"]
    except MarketError as exc:
        await update.effective_message.reply_text(texts.market_unavailable(str(exc)))
        return

    balance = values.get("account_balance")
    plan = await state.risk.plan(
        telegram_id=update.effective_user.id,
        symbol=symbol,
        direction=str(signal["direction"]),
        entry=float(signal["entry_ref"]),
        stop=float(signal["stop_loss"]),
        balance=float(balance) if isinstance(balance, (int, float)) else None,
        risk_pct=float(values.get("risk_per_trade_pct") or state.settings.risk_per_trade_default),
        leverage=int(values.get("max_leverage") or state.settings.default_max_leverage),
        signal_id=str(signal["id"]),
        tp1=float(signal["tp1"]),
        net_rr=float(signal["net_rr"]),
        min_notional=info.min_notional,
        step_size=info.step_size,
        now_ms=int(now_ms),
    )

    await update.effective_message.reply_text(
        texts.position_text(plan, state.settings), reply_markup=ui.menu()
    )


def register(application: Application) -> None:
    application.add_handler(CommandHandler("position", position_command))
