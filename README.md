# CHEF AI TRADING BOT

سیستم تحلیل بازار و تولید سیگنال برای بازار ارزهای دیجیتال. تحلیل، نه ادعا: هر عدد در خروجی ربات باید از داده واقعی و زمان‌دار بیاید و در نبود داده معتبر، پاسخ «معامله نکن» است.

## وضعیت فعلی: فاز ۱ کامل

فاز ۱ فقط زیرساخت است. موتورهای تحلیل هنوز وجود ندارند و ربات این را صریح اعلام می‌کند؛ هیچ قیمت، سیگنال یا آماری از خودش نمی‌سازد.

| بخش | وضعیت |
| --- | --- |
| ربات تلگرام و اتصال امن | فعال |
| مدیریت کاربر، نقش ادمین | فعال |
| تنظیمات قابل تغییر (ریسک، اهرم، موجودی) | فعال |
| دیتابیس PostgreSQL (و SQLite برای توسعه) با مهاجرت نسخه‌دار | فعال |
| لاگ با حذف خودکار مقادیر حساس | فعال |
| Rate limit و خطای سراسری | فعال |
| توقف اضطراری (`/maintenance`) | فعال |
| Health endpoint برای Render | فعال |
| اجرا روی سرور (polling با پروکسی خروجی) | تست شد |
| اتصال webhook از طریق Cloudflare Worker | کد آماده، دیپلوی‌نشده |
| داده بازار (Binance USD-M، فقط داده عمومی) | فعال |
| تحلیل تکنیکال و ساختار بازار (چند تایم‌فریم) | فعال |
| موتورهای سیگنال، ریسک، اخبار، بک‌تست، اسکن و تحلیل‌گر | فازهای ۴ تا ۱۰ |

## پیش‌نیاز

- Python 3.12 یا بالاتر
- یک توکن ربات از [@BotFather](https://t.me/BotFather)
- برای تولید: PostgreSQL

## اجرای محلی

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env      # BOT_TOKEN و در صورت نیاز ADMIN_IDS را پر کنید
python -m chef
```

ربات با polling راه می‌افتد و در `http://localhost:8082/healthz` وضعیت و اتصال دیتابیس را برمی‌گرداند.

## متغیرهای محیطی

| متغیر | پیش‌فرض | توضیح |
| --- | --- | --- |
| `BOT_TOKEN` | — (الزامی) | توکن ربات؛ فقط در environment variable |
| `ADMIN_IDS` | خالی | آیدی عددی ادمین‌ها، با کاما جدا شده |
| `DATABASE_URL` | `sqlite+aiosqlite:///./chef.db` | `postgres://` به‌طور خودکار به درایور asyncpg تبدیل می‌شود |
| `ENVIRONMENT` | `development` | `production` برای هشدارهای سخت‌گیرانه |
| `LOG_LEVEL` | `INFO` | سطح لاگ |
| `PORT` | `8082` | پورت HTTP سرور (health و webhook) |
| `WEBHOOK_BASE_URL` | خالی | آدرس https عمومی که تلگرام می‌بیند؛ خالی یعنی حالت polling |
| `WEBHOOK_PATH` | `/telegram/webhook` | مسیر دریافت آپدیت‌ها |
| `WEBHOOK_SECRET` | خالی | رشته `A-Za-z0-9_-` تا ۲۵۶ کاراکتر؛ همراه با `setWebhook` ثبت می‌شود |
| `TELEGRAM_PROXY` | خالی | پروکسی خروجی برای تماس با تلگرام (`http://`, `socks5://`) |
| `MARKET_BASE_URL` | `https://fapi.binance.com` | آدرس داده عمومی USD-M Futures |
| `MARKET_PROXY` | خالی | پروکسی برای Binance؛ خالی یعنی همان `TELEGRAM_PROXY` |
| `MARKET_TIMEOUT_SECONDS` | `8` | مهلت هر درخواست بازار |
| `MARKET_MAX_WEIGHT_1M` | `1200` | سقف وزن مصرفی در دقیقه |
| `MARKET_SNAPSHOT_MAX_AGE_SECONDS` | `60` | حداکثر سن داده‌ای که «زنده» حساب می‌شود |
| `MARKET_TOP_SYMBOLS` | `8` | تعداد ارزهای `/market` |
| `RISK_PER_TRADE_DEFAULT` | `0.5` | ریسک پیش‌فرض هر معامله (درصد سرمایه) |
| `MAX_RISK_PER_TRADE` | `1.0` | سقف قابل تنظیم ریسک |
| `DEFAULT_MAX_LEVERAGE` | `5` | سقف اهرم |
| `MAX_OPEN_POSITIONS` | `3` | حداکثر معامله همزمان |
| `DAILY_LOSS_LIMIT_PCT` | `3` | حد ضرر روزانه |
| `RATE_LIMIT_PER_MINUTE` | `20` | سقف پیام هر کاربر در دقیقه |
| `TRADE_EXECUTION_ENABLED` | `false` | در فاز ۱ قفل است؛ `true` باعث خطای راه‌اندازی می‌شود |

## تنظیم .env با یک دستور

بدون باز کردن فایل، همه مقدارها را با یک دستور بنویسید:

```bash
cd /srv/projects/chef-ai-trading-bot
python3 -m chef.configure --port 8082 --webhook-url https://chef.example.com --admin-ids 123456789
```

- فقط کتابخانه استاندارد پایتون لازم است، پس قبل از ساختن venv هم کار می‌کند.
- اگر `.env` نباشد از `.env.example` ساخته می‌شود؛ کلیدهای داده‌شده جایگزین (یا از کامنت خارج) می‌شوند و بقیه خطوط دست‌نخورده می‌مانند.
- `WEBHOOK_SECRET` اگر خالی باشد خودکار با `secrets.token_hex(32)` ساخته می‌شود؛ `--rotate-secret` آن را عوض می‌کند و `--polling` هر دو کلید وب‌هوک را خالی می‌کند تا ربات به polling برگردد.
- توکن اگر با `--token` داده نشود، با ورودی مخفی پرسیده می‌شود تا در history ترمینال نماند.
- فایل با دسترسی `600` ذخیره می‌شود و در پایان مقدارهای فعلی را نشان می‌دهد (توکن و secret پوشیده). بعد از آن فقط ربات را ری‌استارت کنید؛ وب‌هوک را خودش ثبت می‌کند.

نکته: خط `root@...:~#` را از ترمینال کپی نکنید؛ فقط خود دستور را بزنید و هر دستور را در یک خط. اگر از پوشه پروژه بیرون هستید، `No module named 'chef'` می‌گیرید — اول `cd /srv/projects/chef-ai-trading-bot`.

## دستورهای فاز ۱

| دستور | کار |
| --- | --- |
| `/start` | خوش‌آمد و ثبت کاربر |
| `/help` | راهنما |
| `/status` | نسخه، محیط، دیتابیس، تعداد کاربر، وضعیت هر موتور |
| `/settings` | نمایش تنظیمات |
| `/risk 0.5` | درصد ریسک هر معامله |
| `/leverage 3` | اهرم (سقف ۵) |
| `/balance 1000` یا `/balance clear` | ثبت یا حذف موجودی برای محاسبه حجم در فاز ۶ |
| `/market` | نمای بازار USD-M از Binance، مرتب بر حجم ۲۴ ساعته |
| `/btc` و `/eth` | قیمت، فاندینگ، Open Interest و کندل ۴ ساعته بیت‌کوین و اتریوم |
| `/analyze BTCUSDT` | داده قرارداد + تحلیل ساختار چند تایم‌فریم (بدون سیگنال) |
| `/admin` | پنل مدیریت (فقط `ADMIN_IDS`) |
| `/maintenance on` / `off` | توقف اضطراری پاسخ‌دهی به کاربران عادی |

`/scan /signals /performance /news /watchlist /position /history` ثبت شده‌اند و هر کدام با ذکر فاز و دلیل، اعلام می‌کنند که هنوز پیاده‌سازی نشده‌اند.

## فاز ۲: موتور داده بازار

- منبع: فقط endpointهای عمومی `fapi.binance.com` (بدون کلید و بدون سفارش).
- داده‌ها: mark/index price، آخرین قیمت، ۲۴ ساعته، فاندینگ و زمان فاندینگ بعدی، Open Interest، بهترین خرید/فروش و اسپرد، کندل‌های 1m/5m/15m/1h/4h/1d و اطلاعات نماد (tickSize، stepSize، حداقل سفارش).
- هر پاسخ با «زمان دریافت» نمایش داده می‌شود و کندل باز (ناقص) هرگز به‌جای کندل بسته استفاده نمی‌شود.
- داده در دیتابیس ذخیره می‌شود: `market_candles`، `market_snapshots`، `market_symbols` و `market_fetch_log` (زمان‌ها به میلی‌ثانیه epoch).
- اگر صرافی جواب ندهد (۴۵۱ برای محدودیت منطقه، ۴۲۹ برای rate limit، timeout)، ربات به‌جای عدد قدیمی می‌گوید «داده بازار در دسترس نیست».
- قیمت و فاندینگ صرافی «تحلیل» نیست: ساختار در فاز ۳، سیگنال در فاز ۵ و حجم معامله در فاز ۶ ساخته می‌شوند. لیکوییدیشن هم endpoint عمومی REST ندارد و فعلاً در دسترس نیست.

## فاز ۳: تحلیل تکنیکال و ساختار بازار

- تایم‌فریم‌ها نقش دارند، نه وزن یکسان: 1D و 4H جهت کلان، 1H ساختار، 15M ناحیه ستاپ، 5M تأیید. 1M فقط برای اصلاح ورود است و در این فاز استفاده نمی‌شود.
- اندیکاتورها: EMA (۲۰/۵۰/۲۰۰)، RSI وایلدر، MACD، ATR وایلدر، VWAP روی پنجره داده، Fisher Transform و Trigger Line.
- ساختار: سوئینگ‌های تأییدشده، HH/HL و LH/LL، BOS، CHoCH، حمایت/مقاومت از سوئینگ‌های چندبار لمس‌شده، Order Block، FVG، Equal Highs/Lows، Liquidity Sweep و تفکیک Breakout از Fakeout.
- تأییدهای همبسته یک خانواده‌اند: RSI و MACD و Fisher حداکثر یک تأیید «مومنتوم» می‌شوند، پس خروجی هیچ‌وقت دو تأیید از یک خانواده را مستقل نمی‌شمارد.
- خروجی: جهت تایم‌فریم بالاتر، وضعیت ساختار هر تایم‌فریم، نواحی مهم، تأییدها، تناقض‌ها، سناریوی مخالف و نقاط ابطال — همه روی کندل‌های بسته و با زمان دریافت داده.
- این فاز سیگنال تولید نمی‌کند: تصمیم ورود، حد ضرر و R:R در فاز ۵ و حجم معامله در فاز ۶ ساخته می‌شوند. CVD، Volume Delta و لیکوییدیشن (فاز ۴) و Fibonacci فعلاً محاسبه نمی‌شوند.

## دیتابیس

مهاجرت‌ها در `chef/db/migrations.py` نسخه‌دار هستند و هنگام بالا آمدن ربات روی `schema_migrations` اعمال می‌شوند. نسخه جدید یعنی یک ورودی تازه در همان تاپل؛ ورودی‌های قدیمی ویرایش نمی‌شوند.

## تست

```bash
python -m pytest -q
```

تست‌ها روی SQLite موقت اجرا می‌شوند و به شبکه یا توکن واقعی نیاز ندارند. همان دستور در `.github/workflows/ci.yml` روی هر push و pull request اجرا می‌شود.

## استقرار روی Render

`render.yaml` یک web service و یک PostgreSQL می‌سازد. مقدارهای `BOT_TOKEN` و `ADMIN_IDS` را در داشبورد Render وارد کنید. نکته مهم: پلن free سرویس را بعد از بی‌کاری می‌خواباند و ربات تا بیدار شدن دوباره پاسخ نمی‌دهد؛ برای ربات همیشه‌روشن پلن always-on لازم است.

## اتصال به تلگرام از طریق Cloudflare

دو حالت اجرا وجود دارد و کد یکی است:

- **polling** (پیش‌فرض): `WEBHOOK_BASE_URL` خالی است و ربات خودش آپدیت‌ها را از تلگرام می‌کشد.
- **webhook**: `WEBHOOK_BASE_URL` روی آدرس https عمومی (دامنه‌ای که Cloudflare Worker روی آن است) ست می‌شود؛ ربات همان لحظه `setWebhook` را با `WEBHOOK_SECRET` انجام می‌دهد، روی `PORT` یک سرور HTTP بالا می‌آورد و آپدیت‌ها را با بررسی هدر `X-Telegram-Bot-Api-Secret-Token` می‌پذیرد.

```bash
openssl rand -hex 32          # WEBHOOK_SECRET
```

در `.env`:

```
WEBHOOK_BASE_URL=https://chef.example.com
WEBHOOK_PATH=/telegram/webhook
WEBHOOK_SECRET=<همان مقدار تصادفی>
PORT=8082
```

سپس ورکر را دیپلوی کنید (جزئیات: [cloudflare/README.md](cloudflare/README.md)):

```bash
cd cloudflare && nano wrangler.toml && npx wrangler deploy
```

بررسی: `curl -s https://chef.example.com/healthz` باید `{"status":"ok",...}` بدهد و در لاگ سرور «webhook registered» دیده شود.

## اگر سرور به تلگرام دسترسی ندارد

اولین چیزی که باید سالم باشد، تماس خروجی خود سرور با تلگرام است؛ بدون آن هیچ رباتی روی این ماشین کار نمی‌کند:

```bash
curl -4 -m 10 -sS -o /dev/null -w '%{http_code}\n' https://api.telegram.org
```

اگر `000` یا `TimedOut` گرفتید (فیلتر یا مسیر مسدود)، دو راه دارید: ربات را روی سرور دیگری اجرا کنید، یا یک پروکسی خروجی روی همین ماشین بدهید:

```bash
python3 -m chef.configure --proxy http://127.0.0.1:10809
```

`TELEGRAM_PROXY` هم برای ارسال پیام و هم برای گرفتن آپدیت‌ها استفاده می‌شود. برای `socks5://` بسته `httpx[socks]` لازم است که در `requirements.txt` هست. با `--proxy ""` پاک می‌شود.

اگر پورت پروکسی باز نباشد، خطای `httpx.ConnectError: All connection attempts failed` می‌گیرید؛ اول مطمئن شوید چیزی روی آن پورت گوش می‌دهد:

```bash
ss -tlnp | grep 10809
```

اگر DNS سرور با resolver اینترنت IPv6 مشکل دارد (خطای `lookup ... on [2001:4860:4860::8888]:53: i/o timeout`)، `/etc/resolv.conf` را روی IPv4 بگذارید:

```
nameserver 1.1.1.1
nameserver 8.8.8.8
```

## امنیت

- کلیدها فقط از environment variable خوانده می‌شوند و هیچ مسیر کدی آن‌ها را چاپ نمی‌کند؛ فیلتر لاگ هر رخداد را قبل از نوشتن پاک می‌کند.
- سفارش‌گذاری واقعی در فاز ۱ وجود ندارد و روشن‌کردنش خطای راه‌اندازی می‌دهد.
- دستورهای ادمین بر اساس `ADMIN_IDS` بررسی می‌شوند و رد شدن درخواست در `audit_events` ثبت می‌شود.
- هر کاربر سقف پیام در دقیقه دارد و خطاها به پیام عمومی فارسی تبدیل می‌شوند، بدون افشای جزئیات.

## ساختار

```
chef/
  config.py           تنظیمات و گاردهای امنیتی
  configure.py        نوشتن .env با یک دستور
  security.py         حذف راز، بررسی ادمین، rate limit
  logging_setup.py    لاگ با فیلتر راز
  db/                 engine، migrations، queries
  services/           runtime و health endpoint
  bot/                app، middleware، users، texts، parsing
  bot/handlers/       core، settings_cmds، admin، unavailable
tests/                تست‌های واحد و یکپارچگی بدون شبکه
docs/                 معماری و گزارش فاز
```

جزئیات معماری و فاصله تا هدف نهایی: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
گزارش فاز ۱: [docs/PHASE-1-REPORT.md](docs/PHASE-1-REPORT.md)
