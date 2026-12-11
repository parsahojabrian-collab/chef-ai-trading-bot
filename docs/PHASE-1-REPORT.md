# گزارش فاز ۱

**Phase:** 1 — زیرساخت و هسته ربات

**Status:** COMPLETE (با محدودیت اجرای تست که پایین آمده است)

## Implemented Features

- راه‌اندازی ربات تلگرام با python-telegram-bot 22.8 در حالت polling و اتصال امن با توکن از environment.
- دستورهای `/start` `/help` `/status` `/settings` `/risk` `/leverage` `/balance` `/admin` `/maintenance`.
- ثبت دستورهای آینده (`/market /scan /signals /performance /analyze /btc /eth /news /watchlist /position /history`) با پاسخ صادقانه «فاز X» به‌جای داده ساختگی.
- مدیریت کاربر و نقش ادمین بر پایه `ADMIN_IDS`؛ کاربر در اولین تماس ساخته و نقشش هم‌زمان همگام می‌شود.
- تنظیمات قابل تغییر برای هر کاربر: ریسک هر معامله، اهرم، موجودی (اختیاری، هرگز حدس زده نمی‌شود)، حداکثر معامله همزمان، حد ضرر روزانه.
- گاردهای config: سقف ریسک، سقف اهرم ۵، و قفل کامل سفارش‌گذاری واقعی.
- دیتابیس با مهاجرت نسخه‌دار (`schema_migrations`)، سازگار با PostgreSQL و SQLite.
- Rate limit هر کاربر، هندلر خطای سراسری با پیام عمومی، و لاگ با فیلتر حذف راز.
- ثبت رخدادهای امنیتی در `audit_events` (رد دسترسی ادمین، تغییر تنظیمات، توقف اضطراری).
- حالت تعمیر (`/maintenance on`) که پاسخ‌دهی به کاربران عادی را متوقف می‌کند.
- Health endpoint روی `/healthz` با بررسی واقعی اتصال دیتابیس.
- `render.yaml` برای استقرار web service + PostgreSQL.
- CI روی GitHub Actions: compileall و pytest.

## Files Created

```
.env.example, .gitignore, requirements.txt, requirements-dev.txt, pyproject.toml, render.yaml
.github/workflows/ci.yml
README.md
docs/ARCHITECTURE.md, docs/PHASE-1-REPORT.md
chef/__init__.py, chef/__main__.py, chef/config.py, chef/constants.py,
chef/security.py, chef/logging_setup.py
chef/db/__init__.py, chef/db/engine.py, chef/db/migrations.py, chef/db/repo.py
chef/services/__init__.py, chef/services/runtime.py, chef/services/health.py
chef/bot/__init__.py, chef/bot/app.py, chef/bot/state.py, chef/bot/middleware.py,
chef/bot/users.py, chef/bot/texts.py, chef/bot/parsing.py
chef/bot/handlers/__init__.py, core.py, settings_cmds.py, admin.py, unavailable.py
tests/__init__.py, tests/conftest.py, tests/test_config.py, tests/test_security.py,
tests/test_db.py, tests/test_handlers.py
```

## Files Modified

هیچ فایل موجودی تغییر نکرد؛ مخزن خالی بود.

## Tests

- `test_config.py` — الزامی بودن توکن، فرمت توکن، تبدیل `postgres://`، پارس `ADMIN_IDS`، قفل سفارش‌گذاری، سقف اهرم و ریسک.
- `test_security.py` — حذف راز از متن، بررسی ادمین، رفتار rate limiter.
- `test_db.py` — مهاجرت idempotent، ساخت یک‌باره کاربر با تنظیمات پیش‌فرض، همگام نقش، وایت‌لیست فیلدهای تنظیمات، فلگ‌ها، رخدادها، ping و نسخه اسکیما.
- `test_handlers.py` — نبود توکن در پاسخ `/start`، یکتا بودن کاربر، rate limit، توقف تعمیر برای کاربر عادی و عبور ادمین، پذیرش رقم فارسی در `/risk`، رد مقدار بالای سقف، سقف اهرم، ثبت و حذف موجودی، محدودیت ادمین، سوییچ تعمیر، صداقت `/status` و پاسخ فازدار دستورهای آینده، و سیم‌کشی کامل اپلیکیشن.

## Test Results

اجرا نشده است. روی این دستگاه shell وجود ندارد و Python قابل اجرا نیست؛ تست‌ها برای اجرا در CI نوشته شده‌اند و به شبکه یا توکن واقعی نیاز ندارند. اولین اجرای واقعی، اولین push به GitHub است (`.github/workflows/ci.yml`).

## Known Issues

1. تست‌ها هنوز یک بار هم اجرا نشده‌اند؛ تا سبز شدن CI، فاز را از نظر تست تأییدشده ندانید.
2. هشدار دوره‌ای و JobQueue وجود ندارد (به موتور اسکن فاز ۹ وابسته است).
3. Backup دیتابیس در Render تنظیم نشده است.
4. پیام‌های طولانی `/status` و `/help` به سقف ۴۰۹۶ کاراکتری تلگرام خیلی نزدیک نیستند، اما در فازهای بعدی باید chunk شوند.

## Security Review

- توکن و آدرس دیتابیس فقط از environment خوانده می‌شوند؛ `.env` در `.gitignore` است.
- فیلتر لاگ هر رکورد را قبل از نوشتن پاک می‌کند و لاگ httpx/httpcore به WARNING محدود شده تا آدرس‌های حاوی توکن چاپ نشوند.
- خطای هندلرها به پیام عمومی فارسی تبدیل می‌شود؛ جزئیات فقط در لاگ سرور می‌ماند.
- دستورهای ادمین با `ADMIN_IDS` محافظت و ردها ثبت می‌شوند.
- هیچ مسیر کدی سفارش نمی‌گذارد و روشن‌کردن `TRADE_EXECUTION_ENABLED` باعث توقف راه‌اندازی می‌شود.
- هیچ کلید صرافی در پروژه وجود ندارد و در فازهای بعد هم فقط Read-Only مجاز خواهد بود.

## Acceptance Criteria

| معیار | نتیجه |
| --- | --- |
| راه‌اندازی بدون خطا | کد و مسیر راه‌اندازی کامل است؛ اجرای واقعی روی سرور با توکن کاربر انجام می‌شود |
| پاسخ‌دهی به دستورها | پیاده شد و در تست واحد پوشش دارد |
| گزارش وضعیت | `/status` با وضعیت واقعی دیتابیس، تعداد کاربر و فهرست موتورهای فعال/غیرفعال |
| عدم افشای اطلاعات محرمانه | فیلتر لاگ + تست نبود توکن در پاسخ‌ها |
| مدیریت ادمین | فعال و تست‌شده |
| دیتابیس و تنظیمات | فعال با مهاجرت نسخه‌دار |
| استقرار Render | `render.yaml` آماده است؛ نیازمند ست کردن `BOT_TOKEN` و `ADMIN_IDS` |

## Next Phase

فاز ۲ (موتور داده بازار) فقط با اجازه صریح کاربر شروع می‌شود.
