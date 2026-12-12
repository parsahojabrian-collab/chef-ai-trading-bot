# گزارش فاز ۵

**Phase:** 5 — موتور سیگنال

**Status:** COMPLETE از نظر کد؛ تست‌ها در CI اجرا می‌شوند.

## Implemented Features

- ارزیابی هر دو سناریو (LONG و SHORT) با داده واقعی؛ ستاپ فقط در جهت تایم‌فریم بالاتر ساخته می‌شود.
- انتخاب ناحیه معاملاتی از نواحی فاز ۳ (حمایت/Order Block/FVG صعودی برای لانگ، مقاومت/Order Block/FVG نزولی برای شورت) و رد ناحیه‌ای که بیش از ۲×ATR از قیمت دور است.
- حد ضرر منطقی: زیر ناحیه (لانگ) یا بالای آن (شورت) با بافر ۰.۱۵×ATR؛ اگر فاصله صفر یا منفی شود، NO TRADE.
- تارگت‌ها: TP1 از نزدیک‌ترین ناحیه مقابل و TP2 از ناحیه بعدی؛ در نبود ناحیه، 2R و 3R.
- R:R خالص پس از کارمزد تیکر دو طرف و اسلیپیج تخمینی؛ کمتر از `SIGNAL_MIN_NET_RR` (پیش‌فرض ۲) → NO TRADE.
- وضعیت‌ها: `WAIT`، `ACTIVE`، `NO TRADE`، `INVALIDATED`، `EXPIRED`.
- شرط ACTIVE: جهت هم‌جهت، تأیید ساختار 1H، حداقل دو خانواده تأیید مستقل، تأیید مستقل مشتقات (Taker)، دو کندل بسته هم‌جهت 5M و بودن قیمت داخل ناحیه ورود. نزدیک شدن قیمت به‌تنهایی ACTIVE نمی‌کند.
- RSI و MACD و Fisher یک خانواده‌اند؛ خروجی هیچ‌وقت دو تأیید از یک خانواده را مستقل نمی‌شمارد.
- پیگیری: `store.track` با کندل‌های بسته بعد از صدور، حد ضرر را INVALIDATED و اعتبار تمام‌شده را EXPIRED می‌کند و لمس TP1 را به‌عنوان رخداد ثبت می‌کند؛ هر تغییر در `signal_updates` append می‌شود.
- خروجی استاندارد CHEF AI | SIGNAL با همه فیلدهای لازم؛ `Confidence` صریحاً اعلام نمی‌شود چون مدل کالیبره نداریم.
- دستورهای `/signal [SYMBOL]` و `/signals`؛ `/status` خط «موتور سیگنال: فاز ۵ — فعال» را نشان می‌دهد.

## Files Created

```
chef/signal_engine/__init__.py
chef/signal_engine/engine.py
chef/signal_engine/store.py
chef/bot/handlers/signals.py
tests/test_signals.py
docs/PHASE-5-REPORT.md
```

## Files Modified

```
chef/config.py            SIGNAL_MIN_NET_RR و SIGNAL_VALIDITY_HOURS
chef/bot/state.py         AppState.signals
chef/bot/app.py           ثبت هندلرهای سیگنال
chef/bot/texts.py         متن سیگنال، فهرست سیگنال‌ها، وضعیت موتور
chef/bot/handlers/core.py وضعیت موتور سیگنال در /status
chef/bot/handlers/unavailable.py  حذف signals/history از فازهای نیامده
chef/db/migrations.py     مهاجرت نسخه ۴ (signals, signal_updates)
.env.example, README.md
tests/test_db.py, tests/test_handlers.py
```

## Tests

- `test_signals.py` — ستاپ کامل → ACTIVE با حد ضرر زیر ناحیه و R:R ≥ ۲؛ R:R کمتر از ۲ → NO TRADE؛ جهت رنج → NO TRADE؛ نبود تأیید ۵ دقیقه → WAIT؛ دوری از ناحیه → WAIT؛ مخالفت Taker → WAIT؛ نبود ATR → NO TRADE؛ وجود همه فیلدهای متن سیگنال؛ «معامله نکن» برای NO TRADE؛ ذخیره و فهرست سیگنال؛ لمس حد ضرر → INVALIDATED؛ پایان اعتبار → EXPIRED؛ وضعیت موتور؛ و تقارن ستاپ شورت.
- `test_db.py` — نسخه اسکیما ۴.
- `test_handlers.py` — ثبت دستورهای `signal` و `signals`.

## Test Results

در CI (`.github/workflows/ci.yml`) روی هر push اجرا می‌شود. تست‌ها ورودی مصنوعی و قطعی دارند، پس منطق ستاپ را می‌سنجند؛ ارزیابی زنده روی داده بازار باید با `/signal` روی سرور بررسی شود.

## Known Issues

1. تارگت‌ها فقط از نواحی فاز ۳ می‌آیند؛ سطوح Fibonacci و اهداف مبتنی بر حجم لیکوییدیشن اضافه نشده‌اند.
2. تأیید ورود 5M ساده است (دو کندل بسته هم‌جهت) و به BOS/CHoCH روی 5M وصل نشده است.
3. هیچ هشدار خودکار نزدیک‌شدن به ورود یا ابطال وجود ندارد (فاز ۹ و JobQueue).
4. `EXPIRED` فقط هنگام اجرای `/signal` بررسی می‌شود؛ بدون آن سیگنال‌ها کهنه می‌مانند.
5. حجم معامله و کنترل ریسک واقعی در فاز ۶ است؛ این فاز فقط درصد پیشنهادی را اعلام می‌کند.
6. هیچ مدل کالیبره‌ای برای Confidence وجود ندارد و عمداً اعلام نمی‌شود.

## Security Review

- سیگنال فقط از داده عمومی و قطعی ساخته می‌شود؛ هیچ کلید و سفارشی اضافه نشد.
- هیچ سود قطعی، نرخ برد یا احتمال ساختگی اعلام نمی‌شود.
- R:R خالص با هزینه‌ها محاسبه می‌شود و آستانه ۲ سخت‌گیرانه اعمال می‌شود.
- هر تغییر وضعیت با دلیل و زمان در `signal_updates` ثبت می‌شود و تاریخچه حذف نمی‌شود.

## Acceptance Criteria

| معیار | نتیجه |
| --- | --- |
| بررسی هر دو سناریو | هر دو ساخته می‌شوند؛ فقط هم‌جهت با تایم‌فریم بالاتر بررسی می‌شود |
| عدم ACTIVE شدن با نزدیکی قیمت | نیازمند ساختار 1H، مشتقات، تأیید 5M و حضور در ناحیه ورود |
| حد ضرر منطقی | بافر ۰.۱۵×ATR زیر/بالای ناحیه؛ فاصله نامعتبر → NO TRADE |
| R:R خالص ≥ ۱:۲ | با کارمزد و اسلیپیج محاسبه و سخت‌گیرانه اعمال می‌شود |
| وضعیت‌های پنج‌گانه | WAIT/ACTIVE/NO TRADE/INVALIDATED/EXPIRED پیاده شد |
| سناریوی مخالف و ابطال | در متن سیگنال از ناحیه فاز ۳ |
| پیگیری و تاریخچه | `signals` + `signal_updates` با مهاجرت نسخه ۴ |
| عدم اعلام Confidence ساختگی | صریح «اعلام نمی‌شود» |

## Next Phase

فاز ۶ (موتور ریسک و حجم: Risk Dollar، Stop Distance، Position Notional، Margin، Position Quantity، سقف‌های ریسک/اهرم/ضرر روزانه و جلوگیری از مارتینگل) فقط با اجازه صریح کاربر شروع می‌شود.
