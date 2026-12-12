"""Position sizing from a balance, a risk percent and a stop distance. No guessing."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

OK = "OK"
REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class PositionPlan:
    symbol: str
    direction: str
    status: str
    balance: float
    risk_pct: float
    risk_amount: float
    entry: float
    stop: float
    tp1: float | None
    stop_distance: float
    stop_distance_pct: float
    leverage: int
    quantity: float
    notional: float
    margin: float
    fees: float
    slippage: float
    total_cost: float
    expected_profit: float
    max_loss: float
    reasons: tuple[str, ...] = ()
    notes: tuple[str, ...] = field(default_factory=tuple)


def plan_position(
    *,
    symbol: str,
    direction: str,
    balance: float | None,
    risk_pct: float,
    entry: float,
    stop: float,
    leverage: int,
    net_rr: float | None = None,
    min_notional: float | None = None,
    step_size: float | None = None,
    fee_pct: float = 0.05,
    slippage_pct: float = 0.03,
    max_risk_pct: float = 1.0,
    max_leverage: int = 5,
) -> PositionPlan:
    direction = "long" if str(direction).lower().startswith("l") else "short"
    reasons: list[str] = []
    notes: list[str] = []

    if balance is None or balance <= 0:
        reasons.append("موجودی حساب ثبت نشده است؛ حجم را حدس نمی‌زنیم (/balance 1000)")
        balance = 0.0
    if risk_pct <= 0:
        reasons.append("درصد ریسک معتبر نیست")
    if risk_pct > max_risk_pct:
        reasons.append(f"ریسک {risk_pct:g}٪ از سقف {max_risk_pct:g}٪ بیشتر است")
    if leverage < 1:
        reasons.append("اهرم معتبر نیست")
    if leverage > max_leverage:
        reasons.append(f"اهرم {leverage} از سقف {max_leverage} بیشتر است")
    if entry <= 0:
        reasons.append("قیمت ورود معتبر نیست")
    if stop <= 0:
        reasons.append("حد ضرر معتبر نیست")
    if direction == "long" and stop >= entry:
        reasons.append("در معامله خرید، حد ضرر باید زیر ورود باشد")
    if direction == "short" and stop <= entry:
        reasons.append("در معامله فروش، حد ضرر باید بالای ورود باشد")

    stop_distance = abs(entry - stop)
    stop_distance_pct = (stop_distance / entry * 100) if entry > 0 else 0.0
    if entry > 0 and stop_distance <= 0:
        reasons.append("فاصله ورود تا حد ضرر صفر است")

    risk_amount = balance * risk_pct / 100
    quantity = risk_amount / stop_distance if stop_distance > 0 else 0.0
    if step_size and step_size > 0:
        quantity = math.floor(quantity / step_size) * step_size
    notional = quantity * entry
    margin = notional / leverage if leverage > 0 else 0.0
    fees = notional * fee_pct / 100 * 2  # ورود و خروج
    slippage = notional * slippage_pct / 100
    total_cost = fees + slippage
    expected_profit = risk_amount * net_rr if net_rr is not None else 0.0

    if quantity <= 0:
        reasons.append("حجم محاسبه‌شده صفر است؛ ریسک یا فاصله حد ضرر را بررسی کنید")
    if min_notional is not None and notional < min_notional:
        reasons.append(
            f"ارزش سفارش {notional:,.2f} USDT زیر حداقل صرافی ({min_notional:,.2f}) است؛ "
            "بزرگ‌کردن حجم یعنی شکستن سقف ریسک"
        )
    if margin > balance:
        reasons.append(f"مارجین لازم {margin:,.2f} از موجودی {balance:,.2f} بیشتر است")

    if net_rr is None:
        notes.append("R:R از سیگنال خوانده نشد؛ سود انتظاری محاسبه نشد")
    notes.append("کارمزد دو طرف و اسلیپیج تخمینی در محاسبه آمده‌اند")
    notes.append("این حجم برای همان حد ضرر است؛ جابه‌جایی حد ضرر حجم را باطل می‌کند")

    return PositionPlan(
        symbol=symbol.upper(),
        direction=direction,
        status=REJECTED if reasons else OK,
        balance=balance,
        risk_pct=risk_pct,
        risk_amount=risk_amount,
        entry=entry,
        stop=stop,
        tp1=None,
        stop_distance=stop_distance,
        stop_distance_pct=stop_distance_pct,
        leverage=leverage,
        quantity=quantity,
        notional=notional,
        margin=margin,
        fees=fees,
        slippage=slippage,
        total_cost=total_cost,
        expected_profit=expected_profit,
        max_loss=risk_amount + total_cost,
        reasons=tuple(reasons),
        notes=tuple(notes),
    )


def symbol_group(symbol: str) -> str:
    """BTC و ETH یک گروه همبسته‌اند؛ بقیه هر کدام گروه خودشان."""
    return "majors" if symbol.upper() in {"BTCUSDT", "ETHUSDT"} else symbol.upper()
