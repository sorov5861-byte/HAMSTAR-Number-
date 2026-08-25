# 💎 Premium Demo Number Bot

A Telegram bot starter project with:

- Channel Join + Verify
- Premium emoji-based inline buttons
- User menu: Get Number / Live Traffic / Support / My Stats
- Admin panel
- Country Add / Edit / Hide / Unhide
- Subscription packages
- Manual payment request + admin approval
- Binance / Bitget wallet settings
- Demo/test stock upload
- Demo traffic editor
- Demo number + 6-digit demo code generator
- SQLite database

## ⚠️ Safety

This project is intentionally limited to **demo/test data**. It does not collect, intercept, forward, or verify real WhatsApp/Telegram/Instagram OTPs.

Telegram's Bot API does not let bots choose arbitrary button background colors. The project uses premium-style emoji labels and layout instead.

## GitHub

1. Create a new GitHub repository.
2. Upload `bot.py`, `requirements.txt`, `.gitignore`, and `.env.example`.
3. Do NOT upload your real bot token.
4. Configure environment variables on your hosting provider.

Required:
- `BOT_TOKEN`
- `ADMIN_ID`

Optional:
- `CHANNEL_ID`
- `SUPPORT_USERNAME`
- `DB_PATH`

## Local test

```bash
pip install -r requirements.txt
export BOT_TOKEN="YOUR_TOKEN"
export ADMIN_ID="YOUR_NUMERIC_ID"
python bot.py
```

On Windows PowerShell:

```powershell
$env:BOT_TOKEN="YOUR_TOKEN"
$env:ADMIN_ID="YOUR_NUMERIC_ID"
python bot.py
```

## Main admin commands

```text
/admin

/country_add 🇧🇩|Bangladesh|WhatsApp
/country_hide 1
/country_show 1
/country_edit 1|🇧🇩|Bangladesh|Telegram

/package_add 1 Month|30|2
/package_edit 1|1 Month|30|2

/stock_add 1|8801000000000
/stock_delete 1
/stock_list 1

/stock_file 1
```

After `/stock_file 1`, upload a `.txt` file containing one demo/test number per line.

Settings:

```text
/set_binance YOUR_WALLET
/set_bitget YOUR_WALLET
/set_support @admin
/set_otpgroup @demo_group
/set_welcome Welcome text
```

Traffic:

```text
/traffic_set 🔥 30 Minute DEMO Traffic

📱 FACEBOOK 1
🇲🇬 MADAGASCAR : HIGH 🟢
🇺🇦 UKRAINE : HIGH 🟢

📱 WHATSAPP 1
🇲🇬 MADAGASCAR : MEDIUM 🟡

⚠️ DEMO / TEST DATA ONLY
```

## Demo generator

After a country is subscribed/unlocked:

```text
Get Number → Country → Demo Code Generator
```

Send:

```text
249738383
```

The bot keeps the first five digits and generates a random demo tail plus a random six-digit demo code.

## Production note

For persistent hosting, use a service that keeps a Python process running. GitHub is source control; GitHub Pages does not run a Telegram polling bot.
