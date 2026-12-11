# گزارش فاز ۲

**Phase:** 2 — موتور داده بازار (Binance USD-M Futures)

**Status:** COMPLETE از نظر کد؛ تست‌ها در CI اجرا می‌شوند و صحت داده با صرافی از این محیط تأیید نشد (پایین توضیح داده شده).

## Implemented Features

- کلاینت `BinanceFuturesClient` روی endpointهای عمومی: `/fapi/v1/time`، `/fapi/v1/exchangeInfo`، `/fapi/v1/klines`، `/fapi/v1/premiumIndex`، `/fapi/v1/openInterest`، `/fapi/v1/ticker/bookTicker`، `/fapi/v1/ticker/24hr`.
- مدیریت خطا با نوع مشخص: `MarketUnavailable` (شبکه/5xx/JSON نامعتبر)، `MarketRejected` (403/451/4xx)، `MarketRateLimited` (429/418 و سقف وزن داخلی).
- تلاش مجدد با backoff برای شبکه و 5xx، و احترام به `Retry-After` برای 429/418 (سقف ۳۰ ثانیه).
- پیگیری وزن از هدر `X-MBX-USED-WEIGHT-1M` و توقف پیش از رد شدن درخواست وقتی سقف دقیقه پر شده.
- زمان سرور صرافی از `/fapi/v1/time` گرفته می‌شود تا «کندل بسته» با ساعت صرافی سنجیده شود، نه ساعت سرور.
- مدل‌های داده: `Candle`، `SymbolInfo`، `MarketSnapshot` (همه با `fetched_at_ms`).
- اعتبارسنجی: حذف کندل تکراری (جدیدترین برنده)، پیدا کردن gap، کنار گذاشتن کندل ناقص/باز، پنجره تازگی داده، رد کندل معیوب (`high < low` یا حجم منفی).
- ذخیره‌سازی: `market_candles` (upsert)، `market_snapshots`، `market_symbols`، `market_fetch_log` — همه زمان‌ها به میلی‌ثانیه epoch، بدون تبدیل منطقه زمانی.
- دستورهای جدید: `/market` (نمای بازار بر اساس حجم ۲۴ ساعته)، `/btc`, `/eth` (قیمت + فاندینگ + OI + کندل ۴ ساعته)، `/analyze SYMBOL` (داده + فیلترهای قرارداد).
- `/status` وضعیت واقعی موتور داده را نشان می‌دهد: «فعال (آخرین داده: …)» یا «خطا: …».
- در صورت نبود داده، پاسخ «داده بازار در دسترس نیست» است و هیچ عدد قدیمی نمایش داده نمی‌شود.

## Files Created

```
chef/market/__init__.py
chef/market/models.py
chef/market/client.py
chef/market/validation.py
chef/market/store.py
chef/market/service.py
chef/bot/handlers/market.py
tests/test_market.py
docs/PHASE-2-REPORT.md
```

## Files Modified

```
chef/config.py          تنظیمات MARKET_*, پروکسی بازار
chef/bot/state.py       AppState.market
chef/bot/app.py         ساخت/بستن سرویس بازار، ثبت هندلرها
chef/bot/texts.py       متن‌های بازار و وضعیت موتور داده
chef/bot/handlers/core.py       وضعیت بازار در /status
chef/bot/handlers/unavailable.py  حذف market/btc/eth/analyze از فاز نیامده
chef/db/migrations.py   مهاجرت نسخه ۲ (چهار جدول بازار)
.env.example, README.md
tests/test_config.py, tests/test_db.py, tests/test_handlers.py
```

## Tests

- `test_market.py` — خواندن مقادیر صرافی، ذخیره snapshot با زمان دریافت، حذف کندل ناقص، ذخیره همه کندل‌های دریافتی، رد تایم‌فریم ناشناخته، خواندن tickSize/stepSize/حداقل سفارش، مرتب‌سازی `/market`، گزارش ۴۵۱ بدون حدس، انتظار پس از 429، توقف روی سقف وزن، dedupe، gap، تازگی، و پاسخ‌های `/btc`, `/market`, `/analyze`, `/status`.
- `test_db.py` — نسخه اسکیما ۲ و مهاجرت idempotent.
- `test_config.py` — https بودن `MARKET_BASE_URL` و fallback پروکسی بازار به `TELEGRAM_PROXY`.

## Test Results

- CI (`.github/workflows/ci.yml`) روی commit `4fb28f1` پاس شد. تست‌ها با `httpx.MockTransport` روی پاسخ‌های نمونه اجرا می‌شوند، پس قرارداد کد و منطق را می‌سنجند.
- دسترسی شبکه از سرور کاربر تأیید شد: `curl -x http://127.0.0.1:20171 .../fapi/v1/ping` کد `200` داد. از موقعیت این محیط، `fapi.binance.com` کد `HTTP 451` (محدودیت منطقه) می‌دهد، پس تطابق عددی با اپ Binance باید از خروجی `/btc` روی سرور بررسی شود.

## Known Issues

1. هیچ جمع‌آوری پیوسته‌ای وجود ندارد؛ داده فقط هنگام اجرای دستور و از طریق REST گرفته می‌شود. تاریخچه کامل نیاز به یک collector زمان‌بندی‌شده دارد.
2. لیکوییدیشن‌ها REST عمومی ندارند؛ فقط از WebSocket `!forceOrder@arr` (فاز ۴) قابل دریافت‌اند و فعلاً «در دسترس نیست» گزارش می‌شوند.
3. WebSocket برای price/OI/order book اضافه نشده است؛ REST با وزن محدود پاسخ می‌دهد.
4. CVD و Volume Delta در این فاز محاسبه نمی‌شوند (فاز ۴).
5. اگر صرافی ۴۵۱ بدهد (محدودیت منطقه‌ای)، هیچ داده‌ای در دسترس نیست تا پروکسی خروجی معتبر ست شود.
6. snapshot فقط برای نمادهایی ساخته می‌شود که در `/market` آمده‌اند؛ هیچ اسکن کامل بازار در این فاز نیست (فاز ۹).

## Security Review

- فقط endpoint عمومی؛ هیچ کلید API، هیچ سفارش و هیچ دسترسی به دارایی وجود ندارد.
- پروکسی از environment خوانده می‌شود و در پیام‌ها یا لاگ‌ها چاپ نمی‌شود.
- خطاها به پیام فارسی کوتاه تبدیل می‌شوند؛ جزئیات در لاگ می‌ماند.
- هیچ تحلیل یا سیگنالی از داده ساخته نمی‌شود؛ متن‌ها صریح می‌گویند «داده، نه سیگنال».
- کندل ناقص و داده کهنه هرگز به‌عنوان داده زنده ارائه نمی‌شوند.

## Acceptance Criteria

| معیار | نتیجه |
| --- | --- |
| تطابق داده با منبع صرافی | مقادیر فقط از پاسخ صرافی می‌آیند؛ دسترسی از سرور با `ping` کد ۲۰۰ تأیید شد و تطابق عددی باید با اپ Binance مقایسه شود |
| مشخص بودن زمان به‌روزرسانی | «زمان دریافت» در همه پاسخ‌ها و `fetched_at_ms` در دیتابیس |
| مدیریت قطعی و خطا | `MarketUnavailable`/`MarketRejected`/`MarketRateLimited` با پیام نبودِ داده |
| عدم استفاده از قیمت قدیمی | پنجره تازگی و رد پاسخ کهنه |
| شناسایی کندل ناقص و تکراری | کندل باز کنار گذاشته می‌شود؛ dedupe و gap تشخیص داده می‌شود |
| ذخیره تاریخی | چهار جدول بازار با مهاجرت نسخه ۲ |
| رعایت rate limit | تلاش مجدد، احترام به `Retry-After`، سقف وزن داخلی |

## Next Phase

فاز ۳ (تحلیل تکنیکال و ساختار بازار) فقط با اجازه صریح کاربر شروع می‌شود. الان دستور `curl -s https://fapi.binance.com/fapi/v1/ping` روی سروری که خروجی‌اش آزاد است باید `{}` بدهد؛ اگر ۴۵۱ داد، همان پروکسی که برای تلگرام ست شده باید برای بازار هم کار کند (`MARKET_PROXY`).
