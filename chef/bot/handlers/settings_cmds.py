"""/settings, /risk, /leverage, /balance."""

from __future__ import annotations

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from chef.bot import texts, ui
from chef.bot.parsing import parse_number
from chef.bot.state import AppState, get_state
from chef.bot.users import current_user_id
from chef.db import repo

MAX_BALANCE = 1_000_000_000.0


async def _values(state: AppState, user_id: str) -> dict[str, object]:
    async with state.session_factory() as session:
        values = await repo.get_settings(session, user_id)
    return values or dict(state.setting_defaults)


async def _save(state: AppState, user_id: str, telegram_id: int, changes: dict[str, object]) -> None:
    async with state.session_factory() as session:
        await repo.update_settings(session, user_id, changes)
        await repo.log_event(session, "settings_changed", telegram_id=telegram_id, detail=changes)
        await session.commit()


async def show_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    user_id = await current_user_id(state, update, context)
    await update.effective_message.reply_text(
        texts.settings_text(await _values(state, user_id), state.settings),
        reply_markup=ui.menu(),
    )


async def risk_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    user_id = await current_user_id(state, update, context)
    cap = state.settings.max_risk_per_trade
    raw = context.args[0] if context.args else None

    if raw is None:
        values = await _values(state, user_id)
        current = float(values.get("risk_per_trade_pct") or state.settings.risk_per_trade_default)
        await update.effective_message.reply_text(
            f"ریسک فعلی هر معامله: {current:g}٪ سرمایه\nبرای تغییر: /risk 0.5 (سقف {cap:g}٪)"
        )
        return

    value = parse_number(raw)
    if value is None or not 0 < value <= cap:
        await update.effective_message.reply_text(texts.number_expected(f"/risk 0.5 (بین ۰ و {cap:g})"))
        return

    await _save(state, user_id, update.effective_user.id, {"risk_per_trade_pct": value})
    await update.effective_message.reply_text(texts.risk_updated(value, cap))


async def leverage_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    user_id = await current_user_id(state, update, context)
    cap = state.settings.default_max_leverage
    raw = context.args[0] if context.args else None

    if raw is None:
        values = await _values(state, user_id)
        current = int(values.get("max_leverage") or cap)
        await update.effective_message.reply_text(
            f"اهرم فعلی: {current} (سقف {cap})\nبرای تغییر: /leverage 3"
        )
        return

    value = parse_number(raw)
    if value is None or value != int(value) or not 1 <= int(value) <= cap:
        await update.effective_message.reply_text(texts.number_expected(f"/leverage 3 (بین ۱ و {cap})"))
        return

    await _save(state, user_id, update.effective_user.id, {"max_leverage": int(value)})
    await update.effective_message.reply_text(texts.leverage_updated(int(value), cap))


async def balance_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    user_id = await current_user_id(state, update, context)
    raw = context.args[0] if context.args else None

    if raw is None:
        values = await _values(state, user_id)
        balance = values.get("account_balance")
        shown = f"{float(balance):,.2f} USDT" if isinstance(balance, (int, float)) else "ثبت نشده"
        await update.effective_message.reply_text(
            f"موجودی ثبت‌شده: {shown}\nبرای ثبت: /balance 1000 و برای حذف: /balance clear"
        )
        return

    if raw.strip().lower() in {"clear", "حذف"}:
        await _save(state, user_id, update.effective_user.id, {"account_balance": None})
        await update.effective_message.reply_text(texts.balance_cleared())
        return

    value = parse_number(raw)
    if value is None or not 0 < value <= MAX_BALANCE:
        await update.effective_message.reply_text(texts.number_expected("/balance 1000"))
        return

    await _save(state, user_id, update.effective_user.id, {"account_balance": value})
    await update.effective_message.reply_text(texts.balance_updated(value))


def register(application: Application) -> None:
    application.add_handler(CommandHandler("settings", show_settings))
    application.add_handler(CommandHandler("risk", risk_command))
    application.add_handler(CommandHandler("leverage", leverage_command))
    application.add_handler(CommandHandler("balance", balance_command))
