# Pre-launch checklist

Tick everything before the site is announced. Items marked **BLOCKER** stop the launch.

## 1. Market data licences (BLOCKER)

Read in December 2026; re-read before launch, because terms change.

* **Finnhub** ([terms](https://finnhub.io/terms-of-service)): *"All plan listed on Finnhub
  website is strictly for personal use unless explicitly stated otherwise"* and you agree
  *"to not redistribute or share access to data or derived results from the data obtained
  from Finnhub with anyone or any 3rd party without written approval from Finnhub."*
  A public website showing quotes to its users is redistribution. **The free key may not
  be used for launch.** Ask Finnhub for written approval or a commercial/redistribution plan.
* **Massive (formerly Polygon.io)** ([individual terms](https://massive.com/legal/individuals-terms-of-service),
  [business terms](https://massive.com/legal/businesses-terms-of-service)): individual
  plans, free ones included, are *"solely for your own personal, non-commercial, and
  non-business purposes"*. Display to your users ("Edge Users") is covered only by the
  **business** terms, and you must also hold any exchange (third-party) agreements and show
  the attribution and delay labels they require. **The free key may not be used for launch.**
  Ask Massive for business pricing (https://massive.com/business).
* The site already shows a "delayed data" badge, a not-investment-advice disclaimer and
  the TradingView attribution for the charts library. Add any attribution text your data
  licences require (footer and stock pages).
* Check `FINNHUB_CALLS_PER_MINUTE` / `MASSIVE_CALLS_PER_MINUTE` against the paid plans' limits.
* [ ] Until the licences are in place: `REGISTRATION_MODE=invite` (or `closed`), and invite
      only people the personal-use terms can cover. Never `open`. `check_env.py` warns about `open`.
* [ ] Once the licences allow public use and you switch to `REGISTRATION_MODE=open` (v1.1.1):
      both Turnstile keys set (DEPLOY.md section 15), `check_env.py` OK, a test sign-up in a
      private window shows the Turnstile box, and the superadmin's Telegram receives the
      "New sign-up" message. Decide `SIGNUPS_GLOBAL_PER_HOUR` for your launch traffic.

## 2. Legal pages and contact

* [ ] `CONTACT_EMAIL` is a real mailbox you read (it is printed on `/privacy`); test it.
* [ ] Read `/privacy` and `/terms` in all four languages. Make sure they match what you do
      (hosting country, Sentry if enabled, backup provider, retention: audit logs 1 year,
      backups 5 weeks). Get a legal review if you serve the EU (GDPR) or Korea (PIPA).
* [ ] The "not investment advice / no real trading" disclaimer is visible (footer, stock pages).
* [ ] v1.2.0: `/terms` and `/privacy` mention the virtual-money simulator ("no deposits, no
      prizes, no real money, ever") and the Telegram delivery of reset links, in all four languages.

## 3. Telegram (BotFather)

* [ ] `/setname`, `/setdescription`, `/setabouttext`, `/setuserpic`.
* [ ] `/setjoingroups` → **Disable** (the bot works in private chats only).
* [ ] `/setprivacy` → **Enable** (it ignores group messages anyway).
* [ ] Commands: the bot sets its own translated `/` menu on start; don't add others.
* [ ] `/setdomain` isn't needed (no Telegram Login widget).
* [ ] The production token isn't used anywhere else (a dev bot uses its own token: one
      poller per token).
* [ ] Webhook mode only if wanted (DEPLOY.md §8); check `getWebhookInfo`.

## 4. Configuration and secrets

* [ ] `python3 scripts/check_env.py .env.prod` passes on the server; the file is `chmod 600`.
* [ ] `.env.prod` and the **age private key** are stored in a password manager (plus an
      offline copy of the key).
* [ ] `TOTP_ENCRYPTION_KEY` is backed up (losing it breaks everyone's 2FA).
* [ ] GitHub `production` environment has a required reviewer; branch protection on `master`.
* [ ] `STACK_SIZE=small` on the 1 GB server; `free -m` and `docker stats` look like DEPLOY.md §2.

## 5. Infrastructure

* [ ] DNS A records for `legendaxad.org` and `www` (and CAA); `https://legendaxad.org` grades A
      or better on SSL Labs; `https://www.legendaxad.org` redirects to it.
* [ ] Azure network security group allows 80 and 443 (and 22, limited to your IP if you
      deploy only from your own computer).
* [ ] `nc -zv <domain> 3000 5432 6379 8000` fails for every port.
* [ ] `https://<domain>/api/v1/internal/telegram/user` → 404.
* [ ] The audit log shows real client IPs (DEPLOY.md §7 smoke test).
* [ ] ufw active, fail2ban running, unattended-upgrades on, SSH keys only.
* [ ] Certificate renewal cron installed; `scripts/renew_certs.sh` runs cleanly by hand.

## 6. Backups and monitoring

* [ ] Backup cron at 03:00, encrypted (age), off-site (rclone) with a bucket lifecycle rule.
* [ ] **A restore drill has passed on the server** (`scripts/restore_drill.sh`).
* [ ] `BACKUP_PING_URL` set and the check alerts you when a day is missed.
* [ ] Uptime monitor on `/api/health`, alerting by email or push.
* [ ] Sentry DSNs set (optional) and a test error has arrived, scrubbed.
* [ ] `scripts/redis_memory.sh` cron installed.

## 7. Product

* [ ] The stock list is loaded (`load_us_stocks`).
* [ ] Register → 2FA → watchlist → alert → Telegram link → alert delivered, on the real domain.
* [ ] Delete-account works and the email can register again.
* [ ] No real trading anywhere: the only orders are paper-trading orders with virtual money,
      and every paper surface (web `/paper`, the order ticket, bot messages) says "Simulation ·
      virtual money". No deposits, no prizes, no payments, no broker connection.
* [ ] Paper trading (v1.2.0) tried with `PAPER_TRADING_ENABLED=superadmin` first: a buy placed
      in market hours fills after 15 minutes, the Telegram fill message arrives, `/stats` and
      the daily report show the paper numbers, the Finnhub calls/minute in `/admin` stay under
      the limit. Then `on`.
* [ ] "Forgot password?" (v1.2.0): with a linked test account the link arrives in Telegram
      and works once; an unknown email gets the same answer; you get the "password reset" alert.
* [ ] Superadmin (v1.1): `scripts/admin.sh show` names your account, 2FA on, admin password
      set; `/admin` opens with the admin password + a code; a second, normal account gets the
      404 page on `/admin`; logged out, `curl -s -o /dev/null -w '%{http_code}' https://<domain>/admin` → 404.
* [ ] Your Telegram is linked, so admin alerts and access requests reach you; `/admin` in the
      bot asks for a code and deletes it.
* [ ] `/request-access` works and the request appears in `/admin/requests` and in Telegram.
* [ ] Known gaps are acceptable for launch: no email verification yet, and users without
      Telegram linked can't reset their password themselves (they ask you for a reset link).
