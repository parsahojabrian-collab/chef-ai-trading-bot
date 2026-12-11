# Cloudflare Worker برای CHEF AI

این ورکر تنها راه ورود آپدیت‌های تلگرام به سرور است. تلگرام به `https://<دامنه عمومی>/telegram/webhook` پست می‌کند، ورکر همان درخواست را با هدرهای اصلی (از جمله هدر secret) به origin می‌فرستد و مسیر health را هم پاس می‌دهد.

## پیش‌نیاز

- دامنه‌ای که zone آن در Cloudflare است.
- دسترسی سرور به origin: یا Cloudflare Tunnel روی سرور (`cloudflared`) با یک hostname مثل `chef-origin.example.com` که به `http://localhost:8080` می‌رود، یا آدرس عمومی سرور.

## مرحله ۱: ربات

در `/srv/projects/chef-ai-trading-bot/.env`:

```
WEBHOOK_BASE_URL=https://chef.example.com
WEBHOOK_PATH=/telegram/webhook
WEBHOOK_SECRET=<openssl rand -hex 32>
PORT=8080
```

`WEBHOOK_SECRET` را با `openssl rand -hex 32` بسازید. ربات خودش هنگام بالا آمدن `setWebhook` را با همین secret انجام می‌دهد؛ لازم نیست دستی به Bot API درخواست بزنید.

## مرحله ۲: استقرار ورکر

```bash
cd /srv/projects/chef-ai-trading-bot/cloudflare
npx wrangler login          # یا: export CLOUDFLARE_API_TOKEN=...
# در wrangler.toml مقدار ORIGIN_URL و مسیر route را با دامنه خودتان عوض کنید
npx wrangler deploy
```

اگر ورکر روی دامنه اختصاصی خودتان باشد، بلوک `[[routes]]` در `wrangler.toml` را از کامنت خارج کنید.

## مرحله ۳: بررسی

```bash
curl -s https://chef.example.com/healthz
# {"status":"ok","db":true,"version":"0.1.0"}

tail -f /var/log/chef.log   # باید «http server listening on :8080» و «webhook registered: ...» را ببینید
```

سپس در تلگرام `/start` و `/status` را بزنید.

## نکته‌ها

- ورکر فقط دو مسیر را رد می‌کند: `GET /healthz` (و `/`) و `POST /telegram/webhook`. بقیه ۴۰۴ می‌شوند.
- secret را ورکر نمی‌خواند؛ خود سرور بررسی می‌کند. درخواست با هدر اشتباه ۴۰۳ می‌گیرد و در لاگ ثبت می‌شود.
- اگر `WEBHOOK_BASE_URL` را در `.env` خالی کنید، ربات به polling برمی‌گردد و وب‌هوک را حذف می‌کند؛ ورکر در آن حالت بی‌استفاده است.
