# گزارش فاز ۸

**Phase:** 8 — بک‌تست، ارزیابی و Paper Trading

**Status:** COMPLETE از نظر کد؛ تست‌ها در CI اجرا می‌شوند.

## Implemented Features

- بک‌تست قطعی یک نسخه استراتژی (`chef-setup-v1`) روی کندل‌های بسته ذخیره‌شده: جهت با EMA20/EMA50، ورود پس از پولبک به EMA20 با بسته‌شدن برگشتی، حد ضرر ۱×ATR، تارگت ۲R، مهلت ۲۴ کندل.
- بدون Lookahead: سیگنال فقط از کندل بسته و ورود از **کندل بعدی**؛ حجم، کارمزد دو طرف و اسلیپیج در محاسبه آمده‌اند.
- بدون Survivorship bias: یک نماد ثابت و بدون حذف معاملات بازنده یا معاملات ناموفق.
- تفکیک نمونه: درون‌زمانی (۷۰٪) و بیرون‌زمانی (۳۰٪) با اعلام نمونه کوچک؛ هیچ بهینه‌سازی پارامتر انجام نمی‌شود تا ادعای overfit نباشد.
- شاخص‌ها: تعداد معامله، Win Rate، Profit Factor، Expectancy (R)، Average R، حداکثر افت (R)، بیشترین ضرر متوالی، Net R، و Sharpe تقریبی فقط با حداقل ۳۰ معامله.
- استراتژی با Net R غیرمثبت در نمونه بیرون‌زمانی «DISABLED» علامت می‌خورد و همان در متن و دیتابیس ثبت می‌شود.
- ذخیره هر اجرا و معاملاتش در `backtest_runs` و `backtest_trades` (مهاجرت نسخه ۷)؛ نتایج برای هر نسخه استراتژی جدا ثبت می‌شوند.
- Paper Trading: `/paper` پوزیشن‌های باز ثبت‌شده فاز ۶ را با کندل‌های ۱۵ دقیقه بعد از ورود می‌بندد — لمس حد ضرر = زیان ریسک، لمس تارگت اول = ۲R، و مهلت تمام‌شده با قیمت بسته شدن.
- `/performance` شاخص‌های معاملات بسته‌شده (Win Rate، PF، Expectancy، خالص USDT، حداکثر افت، ضرر متوالی) را می‌دهد؛ هیچ معامله بازنده‌ای حذف نمی‌شود.
- `/status` خط «بک‌تست و پیپر تریدینگ: فاز ۸ — فعال» را دارد.

## Files Created

```
chef/backtest/__init__.py
chef/backtest/models.py
chef/backtest/engine.py
chef/backtest/store.py
chef/backtest/paper.py
chef/bot/handlers/backtest.py
tests/test_backtest.py
docs/PHASE-8-REPORT.md
```

## Files Modified

```
chef/config.py            BACKTEST_IS_FRACTION، BACKTEST_MIN_TRADES، BACKTEST_MIN_CANDLES، PAPER_TIMEOUT_HOURS
chef/bot/state.py         AppState.backtest
chef/bot/app.py           ثبت هندلرهای backtest/paper/performance
chef/bot/texts.py         متن بک‌تست، پیپر و عملکرد + وضعیت موتور فاز ۸
chef/bot/handlers/core.py وضعیت فاز ۸ در /status
chef/bot/handlers/unavailable.py  حذف history/performance از فازهای نیامده
chef/risk/store.py        بستن پوزیشن و فهرست پوزیشن‌های بسته
chef/db/migrations.py     مهاجرت نسخه ۷ (backtest_runs، backtest_trades)
.env.example, README.md
tests/test_db.py, tests/test_handlers.py
```

## Tests

- `test_backtest.py` — تارگت، حد ضرر (اولویت در کندل دوسویه)، مهلت؛ شاخص‌ها (Win Rate، PF، Expectancy، افت، ضرر متوالی)؛ نتیجه خالی بدون عدد؛ ترتیب درون/بیرون‌زمانی؛ اعلام نمونه کوچک؛ ورود بعد از کندل سیگنال و نبود Lookahead؛ ذخیره اجرا و معاملات؛ بستن پوزیشن پیپر روی حد ضرر با زیان دقیق ریسک؛ و متن‌های بک‌تست/عملکرد که معامله بازنده را پنهان نمی‌کنند.
- `test_db.py` — نسخه اسکیما ۷.
- `test_handlers.py` — ثبت `backtest`، `paper` و `performance`.

## Test Results

در CI (`.github/workflows/ci.yml`) روی هر push اجرا می‌شود. بک‌تست در تست‌ها روی داده مصنوعی قطعی اجرا می‌شود؛ اجرای واقعی با `/backtest BTCUSDT 1h` روی سرور باید با داده ذخیره‌شده انجام شود.

## Known Issues

1. فاندینگ در بک‌تست لحاظ نشده است (داده تاریخی آن در دسترس نیست) و همین در متن نوشته می‌شود.
2. هیچ بهینه‌سازی پارامتری یا Walk-Forward با پنجره‌های غلتان انجام نشده؛ فقط یک تفکیک درون/بیرون‌زمانی و نسخه ثابت است.
3. Sharpe فقط با حداقل ۳۰ معامله و به‌صورت توزیع R گزارش می‌شود؛ بدون سالانه‌سازی.
4. عملکرد بر اساس ارز و تایم‌فریم جداگانه گزارش نمی‌شود؛ فعلاً یک گزارش کلی است.
5. Paper Trading فقط با `/paper` دستی به‌روز می‌شود؛ هیچ زمان‌بندی خودکار وجود ندارد (فاز ۹).
6. هیچ سفارش واقعی وجود ندارد و Paper فقط داخلی است.

## Security Review

- بک‌تست و پیپر فقط از داده عمومی و رکوردهای خود ربات استفاده می‌کنند؛ هیچ کلید صرافی اضافه نشد.
- هیچ معامله بازنده حذف یا بک‌تست دستکاری نمی‌شود؛ معاملات خام در `backtest_trades` ذخیره می‌شوند.
- هیچ سود قطعی یا Win Rate تضمینی اعلام نمی‌شود؛ شرایط نمونه کوچک صریح است.

## Acceptance Criteria

| معیار | نتیجه |
| --- | --- |
| بک‌تست تاریخی | روی کندل بسته ذخیره‌شده، با نسخه استراتژی |
| Out-of-Sample | تفکیک ۷۰/۳۰ با اعلام نمونه کوچک |
| کارمزد و اسلیپیج | در هر معامله لحاظ می‌شود |
| Lookahead و Data Leakage | ورود در کندل بعد و بدون داده آینده |
| Survivorship bias | یک نماد ثابت و بدون حذف بازنده |
| شاخص‌های ارزیابی | Win Rate، PF، Expectancy، Average R، Max DD، ضرر متوالی، Net R، Sharpe تقریبی |
| نتیجه برای هر استراتژی/نسخه | `backtest_runs` با نسخه |
| غیرفعال شدن استراتژی ناموفق | Net R غیرمثبت بیرون‌زمانی → DISABLED |
| Paper Trading | بستن با کندل، حد ضرر/تارگت/مهلت |
| عدم حذف معاملات ناموفق | معاملات خام ذخیره و گزارش می‌شوند |

## Next Phase

فاز ۹ (اسکن خودکار بازار، رتبه‌بندی فرصت‌ها، هشدار نزدیک‌شدن/ابطال/تارگت و گزارش دوره‌ای) فقط با اجازه صریح کاربر شروع می‌شود.
