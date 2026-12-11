# Deploying to production

One Ubuntu 24.04 server running Docker Compose. Images are built by GitHub Actions and
pulled from GHCR, so nothing is built on the server. Only Nginx is exposed (80/443).

```
GitHub tag v1.1.0 ──release.yml──▶ ghcr.io/<owner>/gis-{backend,web,bot}:v1.1.0
                                              │
scripts/deploy.sh v1.1.0 ──ssh──▶ /opt/gis: scripts/server_deploy.sh v1.1.0
                                   pull → migrate (one-off) → restart in order → verify
```

Contents: [This deployment](#this-deployment) · [Server](#1-server) ·
[Memory](#2-memory-on-a-1-gb-server) · [DNS](#3-dns) · [Configuration](#4-configuration) ·
[GitHub](#5-github) · [Certificates](#6-certificates) · [First deploy](#7-first-deploy-step-by-step) ·
[Telegram webhook](#8-telegram-webhook) · [Backups](#9-backups) · [Monitoring](#10-monitoring) ·
[Day-2 operations](#11-day-2-operations) · [Testing locally](#12-the-production-stack-on-your-machine) ·
[Superadmin](#13-the-superadmin) · [Upgrading to v1.1.0](#14-upgrading-from-v100-to-v110) ·
[Turnstile CAPTCHA](#15-turnstile-captcha-open-sign-up) · [Upgrading to v1.1.1](#16-upgrading-from-v110-to-v111)

---

## This deployment

| | |
|---|---|
| Server | Azure, Korea Central, **Standard_B2ts_v2**: 2 vCPU (burstable), ~886 MB RAM + 4 GB swap, x86_64 |
| OS | Ubuntu 24.04, admin user `azureuser`, clock in `Asia/Seoul` |
| Address | `52.141.2.114` |
| Site | **https://legendaxad.org** (`www.legendaxad.org` redirects there) |
| Folder | `/opt/gis`, owned by the `deploy` user (deploys log in as `deploy`) |
| Profile | `STACK_SIZE=small`: the low-memory profile, [section 2](#2-memory-on-a-1-gb-server) |
| Sign-up | `REGISTRATION_MODE=open` from v1.1.1, behind Turnstile and sign-up limits ([section 15](#15-turnstile-captcha-open-sign-up)); `invite` before. Check the market data plans' terms first ([LAUNCH_CHECKLIST.md](LAUNCH_CHECKLIST.md)) |

**Time zones:** the server clock is Asia/Seoul, so the cron lines below run in KST. The
containers run in UTC: logs, the database and the worker's daily purge (03:30 UTC = 12:30 KST)
use UTC.

## 1. Server

Already done: updates, timezone, 4 GB swap, SSH keys only, ufw (22/80/443), fail2ban,
unattended-upgrades, Docker Engine and the compose plugin.

Still to do once, as `azureuser`:

**Azure firewall (network security group).** Azure filters traffic before ufw sees it. In the
portal: the VM → Networking → Inbound port rules must allow **TCP 80 and 443 from Any**
(Let's Encrypt and visitors) and TCP 22. SSH from "Any" is needed if you deploy with the GitHub
Actions workflow (GitHub's runners have changing addresses). If you deploy only from your own
computer, limit the SSH rule to your own IP: that's the stronger setting.

```bash
# Docker: log limits for anything outside compose, containers keep running while dockerd
# restarts, and real client IPs without the userland proxy.
sudo tee /etc/docker/daemon.json >/dev/null <<'EOF'
{
  "userland-proxy": false,
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "5" },
  "live-restore": true
}
EOF
sudo systemctl restart docker

# The deploy user: owns /opt/gis, runs Docker. (The docker group is root-equivalent:
# only this user and you are in it.)
sudo adduser --disabled-password --gecos "" deploy
sudo usermod -aG docker deploy
sudo install -d -m 700 -o deploy -g deploy /home/deploy/.ssh
sudo install -m 600 -o deploy -g deploy /dev/null /home/deploy/.ssh/authorized_keys
sudo install -d -o deploy -g deploy /opt/gis /var/backups/gis /var/log/gis

# If your SSH hardening has an AllowUsers line, add deploy to it:
sudo grep -rn AllowUsers /etc/ssh/sshd_config /etc/ssh/sshd_config.d/ \
  && echo "-> edit that line to: AllowUsers azureuser deploy, then: sudo systemctl reload ssh"

# Backup tools (section 9)
sudo apt -y install age rclone

# Keep the database in RAM and use swap only under pressure (default 60).
echo 'vm.swappiness=20' | sudo tee /etc/sysctl.d/90-gis.conf && sudo sysctl --system >/dev/null
free -m && swapon --show            # swap must show 4G, and be in /etc/fstab
```

The deploy key goes into `/home/deploy/.ssh/authorized_keys` in step B of
[section 7](#7-first-deploy-step-by-step).

**Docker and ufw:** ports that Docker publishes bypass ufw rules. That's fine here, because
only Nginx publishes 80 and 443, which are open anyway. Never add `ports:` to other services.

**Burstable CPU:** a B-series VM earns CPU credits while it runs below its baseline and spends
them above it. When the credits are gone, it is held to the baseline. The stack idled at
about 4–5% of one core in the test (health checks and the worker's 10-second jobs); expect
somewhat more on the VM's slower cores, still well under the baseline. Watch "CPU Credits Remaining" under the VM's Metrics in the Azure portal now and then.

## 2. Memory on a 1 GB server

`STACK_SIZE=small` in `.env.prod` adds `docker-compose.small.yml` on top of
`docker-compose.prod.yml` (`scripts/lib.sh` and `scripts/deploy.sh` do this). It changes:

| Service | Standard profile | Small profile |
|---|---|---|
| Postgres | tuned for 1 GB | `shared_buffers=64MB`, `max_connections=30`, `work_mem=2MB`, no parallel workers, no JIT, 4 TimescaleDB background workers (default 16), telemetry off |
| Redis | `maxmemory 200mb` | `maxmemory 64mb` (still `noeviction`) |
| Backend | 2 uvicorn workers, pool 5+10 | **1** uvicorn worker, pool 3+2 connections, `MALLOC_ARENA_MAX=2` |
| Worker | pool 5+10, 10 jobs at once | pool 2+2, **4** jobs at once (its 7 cron jobs are short and mostly not due; they queue) |
| Web | Node default heap | `NODE_OPTIONS=--max-old-space-size=160`, health check every 30 s |
| Limits | ~3 GB in total | 1.2 GB in total (a ceiling per container, not a reservation) |

**Measured** (the production images with this profile on a local Docker, `docker stats`, MiB):

| Service | Limit | Idle | Busy | Highest sample |
|---|---:|---:|---:|---:|
| nginx | 48 | 20 | 27 | 32 |
| web | 224 | 42 | 72 | 85 |
| backend | 224 | 73 | 83 | 139 (at startup) |
| worker | 192 | 64 | 64 | 112 (during its health check) |
| bot | 160 | 101 | 101 | 128 (during its health check) |
| db | 256 | 38 | 59 | 60 |
| redis | 96 | 11 | 11 | 12 |
| **Total** | 1200 | **~350** | **~410** | **444** |

"Busy" is three logged-in users plus anonymous page loads for 3 minutes, held at Nginx's
20 requests/s per IP limit (about 3,700 successful requests). The stock list load
(6,653 symbols) and invite sign-ups were measured too: the total stayed under 425 MiB. On the
server, Nginx uses less (2 worker processes for 2 vCPUs; the test machine had 14).

**v1.1.0** (admin dashboard, access requests, heartbeats, admin alerts), measured the same way:
idle backend 74, worker 65, web 48, db 39, nginx 11, redis 11 MiB. Busy (3 users plus the
superadmin with `/admin` open, polling the status every few seconds, 3 minutes, ~2,100
requests): backend 82 (highest 98), worker 66 (80), web 71 (82), db 51 (53), nginx 14, redis 11.
The bot was measured A/B (v1.0.0 and v1.1.0 images, same harness, not connected to Telegram):
within 1 MiB of each other, so the table's 101 MiB still holds. **Total: ~350 idle, ~400 busy,
highest sample about 445 MiB** (bot counted at its 128 MiB high).

**v1.1.1** (open sign-up with Turnstile, bot dashboard, daily report), measured the same way
on 2026-12-11 (local Docker, the `docker stats` numbers of this machine run a little lower for
nginx and redis than the table): idle backend 78, worker 65, web 50, db 53, nginx 7, redis 4 MiB.
Busy (3 users plus anonymous pages for 3 minutes, ~3,700 successful requests, the rest Nginx
429s, 33 open sign-ups through the CAPTCHA check): backend 81 (highest 157), worker 65 (123,
during its health check), web 74 (87), db 62, nginx 7 (8), redis 4 (5). The backend's highest
sample is a sign-up: Argon2 hashes with 64 MiB of memory, one at a time (the small profile has
one uvicorn worker and hashing doesn't leave the event loop), so 224 MiB still has headroom.
The daily report takes 0.08 s; the worker's highest sample while it ran was 91 MiB. The bot
was measured A/B against v1.1.0 again: within 1 MiB. **Total: ~360 idle, ~400 busy, highest
simultaneous sample about 495 MiB** (bot counted at its 128 MiB high).

**v1.2.0** (paper trading with the `fill_paper_orders` job every minute, "Forgot password?"),
measured the same way on 2026-12-11 during NYSE hours, so the fill job really filled orders
(against a local market-data stand-in; fill delay set to 1 minute for the test): idle backend 76,
worker 66 (124 during its health check), web 61, db 50, nginx 9, redis 4 MiB. Busy (3 users
browsing, placing simulated orders and opening `/paper` and `/paper/orders`, plus anonymous
pages and "Forgot password?" requests, 3 minutes, ~3,700 successful requests): backend 84
(highest 148), worker 66 (96), web 81 (85), db 66 (67), nginx 9 (10), redis 5. Each fill run took
0.1–0.3 s. The bot was measured A/B against v1.1.1: no increase. **Total: ~370 idle, ~410 busy,
highest simultaneous sample about 500 MiB** (bot counted at its 128 MiB high). One thing this
caught: the worker must not import `app.core.security`, which computes an Argon2 dummy hash
(64 MiB) at import; through the forgot-password module it briefly took the worker's health
check to 186 of its 192 MiB. A test now keeps it out.

So the stack needs **about 350–500 MB**, under the 750 MB target. Ubuntu, dockerd/containerd
and the Azure agent take roughly 250 MB more, which leaves a little free RAM and the 4 GB
swap for spikes: a deploy's one-off `migrate` container (~100 MB), backups, image pulls.

Where the memory goes: the bot's ~100 MB is mostly aiogram, which builds a pydantic model
for every Telegram type at import. The Python services' health checks start a second
interpreter for a moment (bot +25 MB every 30 s, worker +80 MB every 60 s); the limits leave
room for that.

**Watching it:**

```bash
free -m                                   # "available" should stay above ~100 MB
docker stats --no-stream                  # per container, against its limit
scripts/redis_memory.sh                   # Redis use against its 64 MB maxmemory
sudo dmesg -T | grep -i -E "out of memory|oom" | tail   # anything killed?
docker inspect -f '{{.Name}} restarts={{.RestartCount}} oom={{.State.OOMKilled}}' $(docker ps -q)
```

If one service keeps hitting its limit, raise that limit in `docker-compose.small.yml`. If
the server swaps all the time (`vmstat 5`: non-zero `si`/`so` columns for minutes), move to a
VM with 2 GB or more (e.g. Standard_B2s_v2 with 8 GB) and set `STACK_SIZE=standard`. No data
migration is needed: resize the VM in the portal and redeploy.

## 3. DNS

At the registrar or DNS host of `legendaxad.org`:

| Type | Name | Value |
|---|---|---|
| A | `@` (legendaxad.org) | `52.141.2.114` |
| A | `www` | `52.141.2.114` (or `CNAME www → legendaxad.org`) |
| CAA (optional) | `@` | `0 issue "letsencrypt.org"` |

No `AAAA` records: the VM has no public IPv6 address. Check both names before section 6:

```bash
dig +short legendaxad.org      # 52.141.2.114
dig +short www.legendaxad.org  # 52.141.2.114
```

## 4. Configuration

As `deploy` in `/opt/gis`. The first run of `scripts/deploy.sh` copies the compose files,
`nginx/`, `scripts/` and `.env.prod.example` here and then stops because `.env.prod` is
missing ([section 7](#7-first-deploy-step-by-step), step E).

```bash
cd /opt/gis
cp .env.prod.example .env.prod && chmod 600 .env.prod
python3 scripts/check_env.py --fill-secrets .env.prod   # generates every empty secret; prints only names
nano .env.prod
python3 scripts/check_env.py .env.prod                  # must end with ".env.prod: OK"
```

`--fill-secrets` writes random values for `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `JWT_SECRET`,
`BOT_API_SECRET`, `TOTP_ENCRYPTION_KEY`, `TELEGRAM_WEBHOOK_SECRET` and
`TELEGRAM_WEBHOOK_PATH`, but only where the value is empty. It never overwrites a value,
because changing the database password or the 2FA key later would lock you out of the data.

Then set these by hand in `nano`:

```ini
DOMAIN=legendaxad.org
WWW_REDIRECT=true
GHCR_OWNER=<your GitHub user, lowercase>
CONTACT_EMAIL=<a mailbox you read; shown on /privacy>
LETSENCRYPT_EMAIL=<your email; certificate expiry warnings>
STACK_SIZE=small
REGISTRATION_MODE=invite   # or open, with the two Turnstile keys (section 15)
TURNSTILE_SITE_KEY=<from Cloudflare; required for open>
TURNSTILE_SECRET_KEY=<from Cloudflare; required for open>
FINNHUB_API_KEY=<key>
MASSIVE_API_KEY=<key>
TELEGRAM_BOT_TOKEN=<the PRODUCTION bot's token>
TELEGRAM_BOT_USERNAME=<its username, without @>
BOT_MODE=polling            # webhook after the certificate exists (section 8)
```

**Use a separate bot for production** (BotFather → /newbot). Telegram delivers a bot's updates
to only one receiver: if the dev stack and the server use the same token, they keep cutting
each other off (`TelegramConflictError` in the logs), and a webhook set by the server stops the
dev bot completely.

`check_env.py` refuses placeholders, short or reused secrets, an invalid Fernet key, a file
other users can read, and any attempt to turn off `COOKIE_SECURE` or `TRUST_PROXY_HEADERS`. It
refuses `REGISTRATION_MODE=open` without both Turnstile keys (or with Cloudflare's test keys),
warns about `REGISTRATION_MODE=open` (data-plan terms), unencrypted backups and a missing
off-site copy.

**Copy `.env.prod` into your password manager now** (`cat .env.prod` once, on the server).
`TOTP_ENCRYPTION_KEY` matters most: without it, 2FA secrets can't be decrypted. Then
`POSTGRES_PASSWORD`.

## 5. GitHub

**Secrets.** The application secrets (JWT, database password, bot token…) are never stored in
GitHub; they live only in `/opt/gis/.env.prod`. GitHub needs only what the deploy workflow uses:

| Secret | Where | Value |
|---|---|---|
| `GITHUB_TOKEN` | built in | nothing to set; release.yml has `packages: write` |
| `DEPLOY_HOST` | environment `production` | `52.141.2.114` |
| `DEPLOY_USER` | environment `production` | `deploy` |
| `DEPLOY_SSH_KEY` | environment `production` | the **private** half of a new key used only for deploys (`gis_deploy`, step B) |
| `DEPLOY_KNOWN_HOSTS` | environment `production` | `ssh-keyscan -t ed25519 52.141.2.114`, checked against the server's own fingerprint (step B) |
| `DEPLOY_PORT` | environment `production` | optional, default 22 |
| `E2E_FINNHUB_API_KEY`, `E2E_MASSIVE_API_KEY` | repository | optional, manual e2e runs only |

Create the `production` environment under Settings → Environments, add yourself as a
**required reviewer**, and limit deployments to tags `v*`.

**Variables** (optional): `IMAGE_PLATFORMS`. Images are built for `linux/amd64` only, because
the server is x86_64. Set it to `linux/amd64,linux/arm64` if you ever add an ARM server.

Also turn on Dependabot alerts and secret scanning, and protect `master` (require the CI checks).

**Releasing:** pushing a tag `vX.Y.Z` runs release.yml, which builds and pushes the three images.

**Pulling on the server:** the packages are private when the repository is private. The
server logs in once as `deploy` with a **classic** personal access token that has only
`read:packages` (step D). Making the three packages public instead also works, but then
anyone can download the code inside the images.

## 6. Certificates

Let's Encrypt, HTTP-01 challenge. One certificate covers `legendaxad.org` and, with
`WWW_REDIRECT=true`, `www.legendaxad.org`. Nginx sends `www` and plain HTTP to
`https://legendaxad.org` with a 301.

```bash
cd /opt/gis
STAGING=1 scripts/init_letsencrypt.sh     # dry run against the staging CA: saves nothing
scripts/init_letsencrypt.sh               # the real one; Nginx starts with it
```

**How the first certificate is obtained:** Nginx can't start without a certificate, so it is
not used for this. The script checks DOMAIN, LETSENCRYPT_EMAIL and DNS, stops Nginx if it
runs, checks that port 80 is free, and runs certbot **standalone**: certbot itself answers the
challenge on port 80. Then Nginx starts with the real certificate and the script checks
`https://DOMAIN/api/health`. If certbot fails, the message says what to check (DNS, `ufw`, the
Azure network security group's port 80 rule) and Nginx is started again if it was running.
The dry run (`STAGING=1`) tests all of that without using up Let's Encrypt's rate limits
(5 failed validations per hour per name) and **saves nothing**, so there is nothing to delete
afterwards. If a certificate already exists the script says so and stops; `FORCE=1` gets a
new one anyway.

(Up to v1.0.0 the script started Nginx with a temporary self-signed certificate and deleted it
while Nginx was still starting: Nginx crash-looped and the challenge failed with "Connection
refused". It also ran `rm -rf certbot/conf/...` as `deploy`, which fails: see below.)

**Who owns the files:** certbot runs as root inside its container, so everything under
`certbot/conf` belongs to root and is not readable by `deploy` (`live/` is mode 700). None of
the scripts touch it from the host; they go through the certbot container
(`scripts/dc.sh run --rm --entrypoint sh certbot -c '…'`). Don't `sudo rm` in there by hand.
A public copy of the certificate (no key) goes to `state/cert.pem` after each deploy, issue and
renewal, so `/admin` can show the expiry date.

**Renewal:** certificates last 90 days and are renewed when 30 days are left, through the
running Nginx (webroot: `/.well-known/acme-challenge/`). If Nginx happens to be stopped, the
renewal uses standalone mode instead. In `deploy`'s crontab (`crontab -e`):

```cron
17 3,15 * * *  /opt/gis/scripts/renew_certs.sh >> /var/log/gis/renew.log 2>&1
```

Check the expiry date with
`echo | openssl s_client -connect legendaxad.org:443 -servername legendaxad.org 2>/dev/null | openssl x509 -noout -enddate -ext subjectAltName`,
or on `/admin` (App card). The admin also gets a Telegram alert below 14 days.

**Adding www later:** if a certificate already exists without `www`, set `WWW_REDIRECT=true`
and run `scripts/dc.sh run --rm certbot certonly --webroot -w /var/www/certbot --expand -d legendaxad.org -d www.legendaxad.org`,
then `scripts/dc.sh exec nginx nginx -s reload`.

OCSP stapling is off on purpose, because Let's Encrypt ended its OCSP service in 2025. HSTS is
sent with `includeSubDomains` but without `preload`.

## 7. First deploy, step by step

Steps marked **Mac** run on your computer in the repo folder. Steps marked **server** run
over `ssh azureuser@52.141.2.114`.

**A. GitHub repository (Mac).** Create an empty **private** repository on github.com (no
README). Then commit your work and:

```bash
git remote add origin git@github.com:<you>/<repo>.git
git push -u origin master develop
```

The CI workflow runs on the push (backend on SQLite and on TimescaleDB, bot, web, audits,
gitleaks). Wait for it to pass.

**B. Deploy key (Mac).** A key used only for deploys:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/gis_deploy -N "" -C "gis deploy"
cat ~/.ssh/gis_deploy.pub                        # -> the server, below
ssh-keyscan -t ed25519 52.141.2.114 > /tmp/gis_known_hosts
ssh-keygen -lf /tmp/gis_known_hosts              # compare with the server's fingerprint:
ssh azureuser@52.141.2.114 'ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub'
```

On the **server**, put the public key in place and check the login from the Mac:

```bash
sudo nano /home/deploy/.ssh/authorized_keys      # paste the gis_deploy.pub line
```
```bash
ssh -i ~/.ssh/gis_deploy deploy@52.141.2.114 'id && docker ps'   # Mac: shows the docker group, no error
```

**C. GitHub settings (browser).** Settings → Environments → New environment `production`:
required reviewer = you, deployment branches and tags = tag pattern `v*`. Add the environment
secrets from [section 5](#5-github): `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY` (the whole
content of `~/.ssh/gis_deploy`), `DEPLOY_KNOWN_HOSTS` (the content of `/tmp/gis_known_hosts`).

**D. Build and push the images (Mac).**

```bash
git checkout master && git merge --ff-only develop && git push   # if you work on develop
git tag -a v1.0.0 -m "v1.0.0" && git push origin v1.0.0
```

Actions → **Release** builds `ghcr.io/<you>/gis-backend`, `gis-web` and `gis-bot` with tags
`v1.0.0` and `latest`, and pushes them (about 5–10 minutes). The packages appear under your
GitHub profile → Packages. Now let the server pull them. Create a classic token at
github.com → Settings → Developer settings → Personal access tokens → Tokens (classic), scope
**`read:packages` only**, no expiry or a long one. Then on the **server**:

```bash
sudo -iu deploy
docker login ghcr.io -u <you>          # paste the token as the password
docker pull ghcr.io/<you>/gis-bot:v1.0.0 >/dev/null && echo pull-ok
exit
```

**E. First run of the deploy (Mac).** It copies the files and stops because `.env.prod` is
missing:

```bash
DEPLOY_HOST=52.141.2.114 SSH_KEY=~/.ssh/gis_deploy scripts/deploy.sh v1.0.0
# ... "missing /opt/gis/.env.prod (copy .env.prod.example)"
```

**F. `.env.prod` (server, as deploy).** Follow [section 4](#4-configuration):
`--fill-secrets`, then `nano` the values for this server, then
`check_env.py` until it says OK. Copy the file into your password manager.

**G. Deploy (Mac).** Same command again:

```bash
DEPLOY_HOST=52.141.2.114 SSH_KEY=~/.ssh/gis_deploy scripts/deploy.sh v1.0.0
```

It copies the tag's deploy files, then runs `scripts/server_deploy.sh v1.0.0` on the server:
checks `.env.prod`, pulls the images, starts db + redis, runs the migrations once, then
backend + worker, then web + bot (each waits for its health check). There is no certificate
yet, so it skips Nginx and says so. At the end, deploy.sh reads the server's `.env.tag` back to
confirm the tag is live.

**If a step fails** the output ends with, for example,
`ERROR: deploy of v1.0.0 failed at step 'migrations' (exit 1).`, a hint for that step, and
`still deployed: v0.9.0` (or "nothing yet"). `.env.tag` is left alone, so the old version keeps
running and `scripts/dc.sh` keeps managing it. Fix the cause and run the same command again.
You can also run the server half directly on the server:
`cd /opt/gis && scripts/server_deploy.sh v1.0.0` (as deploy).

**H. Certificate (server, as deploy).** DNS must resolve first ([section 3](#3-dns)).

```bash
cd /opt/gis
STAGING=1 scripts/init_letsencrypt.sh      # nothing to clean up afterwards
scripts/init_letsencrypt.sh
crontab -e     # add the renew line from section 6 (and the backup lines from section 9)
```

**I. Stock list and your own account (server, as deploy).**

```bash
cd /opt/gis
scripts/dc.sh exec backend python -m app.scripts.load_us_stocks   # one Finnhub call
scripts/invite.sh create --note "admin"     # prints a code and https://legendaxad.org/register?invite=...
```

Open the link, register, log in, and turn on 2FA under Settings. Then make that account the
superadmin and set the admin password ([section 13](#13-the-superadmin)):

```bash
scripts/admin.sh promote --email you@example.com
scripts/admin.sh set-password                # asks twice; 16+ characters, not your login password
```

**J. Webhook (optional).** [Section 8](#8-telegram-webhook).

**K. Checks.** From the Mac:

```bash
curl -sI https://legendaxad.org | head -1                                        # HTTP/2 200
curl -s https://legendaxad.org/api/health                                         # {"status":"ok"}
curl -sI https://www.legendaxad.org/watchlists | grep -i -E "^HTTP|^location"     # 301 -> https://legendaxad.org/watchlists
curl -sI http://legendaxad.org/ | grep -i -E "^HTTP|^location"                   # 301 -> https://legendaxad.org/
curl -s -o /dev/null -w '%{http_code}\n' https://legendaxad.org/api/v1/internal/telegram/user  # 404
curl -s -o /dev/null -w '%{http_code}\n' https://legendaxad.org/api/v1/stocks/AAPL              # 404
curl -s -o /dev/null -w '%{http_code}\n' https://legendaxad.org/telegram/                       # 404
curl -s -o /dev/null -w '%{http_code}\n' https://legendaxad.org/admin                          # 404 (logged out)
curl -sI https://legendaxad.org | grep -i -E "strict-transport|content-security"  # both present
curl -sk --resolve x.invalid:443:52.141.2.114 https://x.invalid/ ; echo "exit $?"  # handshake refused (non-zero)
nc -zv -w 3 52.141.2.114 3000 5432 6379 8000 8081 2>&1 | grep -c succeeded      # 0
```

On the **server** (as deploy, in `/opt/gis`):

```bash
scripts/dc.sh ps                              # 7 services, all "healthy"
scripts/dc.sh exec -T db psql -U gis -d gis -c \
  "select event, ip, created_at from audit_logs order by id desc limit 5"   # YOUR public IP, not 172.30.x.x
free -m; docker stats --no-stream             # section 2
scripts/redis_memory.sh
scripts/backup.sh                             # once by hand (section 9 first)
```

In a browser: sign-up without a code is refused ("A valid invite code…"), a used code is
refused, the stock page shows a chart, an alert can be created, and Telegram links from
Settings. Test TLS at https://www.ssllabs.com/ssltest/analyze.html?d=legendaxad.org (expect A
or A+). Finally, `sudo reboot` once and check that everything comes back by itself
(`scripts/dc.sh ps` after 2 minutes).

**Downtime:** each changed container is recreated once, in order. The web is down for about
5 seconds per deploy.

## 8. Telegram webhook

Polling works and needs no inbound traffic. With a webhook, Telegram calls the bot through
Nginx instead (`https://legendaxad.org/telegram/webhook/<secret path>`), and the bot stops
polling Telegram all day. The certificate must exist first.

1. In `.env.prod` (server): `BOT_MODE=webhook`. `TELEGRAM_WEBHOOK_SECRET` and
   `TELEGRAM_WEBHOOK_PATH` were already filled in by `--fill-secrets`. Run `check_env.py`.
2. Redeploy the same tag from the Mac:
   `DEPLOY_HOST=52.141.2.114 SSH_KEY=~/.ssh/gis_deploy scripts/deploy.sh v1.0.0`.
   The bot restarts and calls `setWebhook` with the secret. Nginx is recreated with the new
   path (the location only exists for that exact path, POST only).
3. Check on the **server**, so the token never leaves it:

   ```bash
   cd /opt/gis
   token="$(bash -c 'source scripts/lib.sh && env_value TELEGRAM_BOT_TOKEN')"
   curl -s "https://api.telegram.org/bot${token}/getWebhookInfo" | python3 -m json.tool | grep -v '"url"'
   unset token
   ```

   Expect `pending_update_count` 0 and no `last_error_message`. (The `grep -v` keeps the secret
   path off your screen.) Then send `/start` to the bot in Telegram.
4. `scripts/dc.sh logs --since 5m bot` shows the webhook start. Nginx's
   access log shows the path as `/telegram/webhook/[redacted]`.

Back to polling: set `BOT_MODE=polling` and redeploy. The bot calls `deleteWebhook` first.
`DROP_PENDING_UPDATES=true` discards updates that queued while the bot was down.

## 9. Backups

`scripts/backup.sh`: `pg_dump` (custom format), checked with `pg_restore --list`, then
encrypted with **age**, rotated (7 daily + 4 weekly) and copied off-site with **rclone**.

1. **Encryption key, on your own computer, not the server:**
   `age-keygen -pq=false -o gis-backup-key.txt`. Put the printed public key (`age1…`) in
   `BACKUP_AGE_RECIPIENT`. Keep `gis-backup-key.txt` in your password manager, plus an
   offline copy. Without it, the backups can't be read.
   (`-pq=false` makes a classic X25519 key that Ubuntu's `age` 1.1 understands. age ≥ 1.3
   defaults to post-quantum `age1pq1…` keys, which need age ≥ 1.3 on the server too.)
2. **Off-site:** create a bucket (e.g. Backblaze B2 or Azure Blob Storage) and a key limited to
   that bucket. Then as `deploy`, run `rclone config` to add a remote, e.g. `b2`. Set
   `RCLONE_REMOTE=b2:my-gis-backups/gis`. The script only **copies** and never deletes, so
   give the bucket a lifecycle rule (e.g. "delete files 40 days after upload") and, where
   available, object lock or a key without delete permission. A compromised server then
   can't erase the off-site copies.
3. **Schedule** (`crontab -e` as `deploy`; times are KST):

   ```cron
   MAILTO=""
   0 3 * * *     /opt/gis/scripts/backup.sh >> /var/log/gis/backup.log 2>&1
   */10 * * * *  /opt/gis/scripts/redis_memory.sh --quiet >> /var/log/gis/redis.log 2>&1
   ```

   Set `BACKUP_PING_URL` to a healthchecks.io (or similar) check URL to get an alert when a
   backup doesn't arrive. Each successful run also writes `state/backup.json` (time, file,
   size; no data), which `/admin` shows, and the superadmin gets a Telegram alert when the last
   backup is older than 26 hours. A dump of this database takes seconds and doesn't block the site.

### Restore

```bash
# Into a NEW database (never over the live one), from a local file or straight from the remote:
BACKUP_AGE_IDENTITY=~/gis-backup-key.txt scripts/restore.sh /var/backups/gis/daily/gis-20270101T030000Z.dump.age
BACKUP_AGE_IDENTITY=~/gis-backup-key.txt scripts/restore.sh b2:my-gis-backups/gis/daily/gis-20270101T030000Z.dump.age gis_restored
```

It creates the database, runs `timescaledb_pre_restore()`, `pg_restore`,
`timescaledb_post_restore()` and `ANALYZE`, then prints row counts. The TimescaleDB version
must match the dump's: the image tag is pinned (`timescale/timescaledb:2.32.2-pg16`) for
this reason. Upgrade it deliberately, never via `latest`.

**Switching the site to a restored database** (an outage of a minute or two):

```bash
scripts/dc.sh stop backend worker web bot
scripts/dc.sh exec db psql -U gis -d postgres -c 'ALTER DATABASE gis RENAME TO gis_broken_20270101' \
                                              -c 'ALTER DATABASE gis_restored RENAME TO gis'
scripts/dc.sh up -d --wait
```

Drop `gis_broken_…` once you're sure. Then remove the private key from the server (`shred -u`).

### Restore drill (monthly)

```bash
BACKUP_AGE_IDENTITY=~/gis-backup-key.txt scripts/restore_drill.sh
```

It takes a fresh backup, restores it **from the off-site copy** into a scratch database,
compares tables, Alembic version and row counts with the live database, checks the
hypertable, and drops the scratch database. Bring the key to the server only for the drill.
On this 1 GB server, run it at a quiet time: the scratch database briefly doubles the
database's disk use and adds some memory pressure.

## 10. Monitoring

* **Uptime:** an external monitor (UptimeRobot, Better Stack, healthchecks.io…) on
  `https://legendaxad.org/api/health`. It returns 200 `{"status":"ok"}`, or 503 `degraded` when
  the backend is unreachable, and reveals nothing else.
* **Containers:** `scripts/dc.sh ps` shows each health check (Nginx, web, backend, worker via arq's
  Redis health key, bot via its heartbeat file, db, redis). `restart: unless-stopped`
  restarts crashed containers. An unhealthy container is *not* restarted automatically,
  so the uptime monitor is what alerts you.
* **Memory and CPU:** [section 2](#2-memory-on-a-1-gb-server), and "CPU Credits Remaining" in
  the Azure portal.
* **Errors:** set `SENTRY_DSN` (backend, worker, bot) and `SENTRY_DSN_WEB` (website).
  Events are scrubbed of passwords, tokens, cookies, Authorization headers, request bodies
  and query strings before they leave the server.
* **/admin** (superadmin only, [section 13](#13-the-superadmin)): green/amber/red cards for the
  services' heartbeats (backend, worker's last alert check, bot), database, Redis, data
  providers, alerts, security, server memory/disk, certificate and last backup, refreshed every
  30 s. It reads `/proc` and the `state/` folder: no Docker socket is mounted anywhere.
* **Telegram alerts to the superadmin** (at most one per problem per hour), from the worker
  every minute: a stale heartbeat (worker or bot silent for 3× its interval), Redis above 80% of
  maxmemory, available host memory below 80 MB, a data provider rate-limiting us 5+ times in an
  hour, the certificate under 14 days, no backup for 26 hours. They need the superadmin's
  Telegram linked (Settings → Telegram).
* **Logs:** JSON lines, rotated by Docker (10 MB × 5 per container).
  `scripts/dc.sh logs -f --since 10m backend`. Nginx logs carry no query strings, and the webhook
  path is masked.

### Watching Redis memory

Redis runs with `maxmemory-policy noeviction` and `maxmemory 64mb` in the small profile
(container limit 96 MB; `200mb`/256 MB in the standard one). arq keeps queued jobs as keys
with expiry times, so a `volatile-*` policy could evict jobs that haven't run yet, and
`allkeys-*` would evict anything. With `noeviction`, a full Redis **rejects writes** (the API
returns errors on requests that cache data) instead of silently losing jobs. So watch it:

```bash
scripts/redis_memory.sh          # "redis: 3% of maxmemory (…), 812 keys, policy noeviction, OOM errors 0, …"
```

It exits 1 at 80% (`REDIS_WARN_PERCENT`); the cron line in section 9 logs it every 10 minutes
(set `MAILTO` to your address instead of `""` to be mailed, if the server can send mail).
Normal use is a few MB (11 MiB measured, including Redis itself): market data is cached with
TTLs, and rate-limit keys expire. If it climbs, see what is using it with
`scripts/dc.sh exec redis redis-cli --bigkeys` and `scripts/dc.sh exec redis redis-cli info keyspace`.
Raise `--maxmemory` (and the container limit, keeping ~30% headroom) in
`docker-compose.small.yml`.

## 11. Day-2 operations

All server commands as `deploy` in `/opt/gis`. `scripts/dc.sh` is `docker compose` with the
right files (`docker-compose.prod.yml`, plus `docker-compose.small.yml` when `STACK_SIZE=small`,
`.env.prod`, `.env.tag`).

| Task | How |
|---|---|
| Deploy a new version | tag `vX.Y.Z` → wait for Release → `scripts/deploy.sh vX.Y.Z` from the Mac (or Actions → Deploy) |
| **Rollback** | `scripts/deploy.sh $(cut -d= -f2 /opt/gis/.env.tag.previous)`. Migrations are **not** reversed. If the bad release added a migration, either keep the schema (migrations here only add things, so old code usually runs on it) or run `alembic downgrade <rev>` in the migrate container first, after taking a backup |
| Invite someone | `/admin/invites` (link with Copy, Share and a QR code), `/invite 14 note` in Telegram, or `scripts/invite.sh create --note "beta"` (`--count 5`, `--days 30`, `--no-expiry`) |
| Access requests | `/admin/requests` or `/requests` in Telegram: Approve creates a 14-day invite and shows its link; nothing is emailed (send it yourself) |
| Disable a user | `/admin/users`: Disable (all their sessions end; they can't log in), Enable, or End all sessions |
| See or revoke invites | `scripts/invite.sh list` (`--all` includes used ones), `scripts/invite.sh revoke <id>` |
| Close or open sign-up | `REGISTRATION_MODE=closed` (or `invite`, `open`) in `.env.prod`, then `scripts/dc.sh up -d backend`. Keep it at `invite` or `closed` while the market data plans are personal-use ones |
| Restart one service | `scripts/dc.sh restart worker` |
| Shell into the DB | `scripts/dc.sh exec db psql -U gis -d gis` |
| Rotate `JWT_SECRET` | edit `.env.prod`, `scripts/dc.sh up -d backend worker`: everyone is logged out |
| Rotate `BOT_API_SECRET` | edit, then `scripts/dc.sh up -d backend worker bot` together |
| Rotate `POSTGRES_PASSWORD` | `scripts/dc.sh exec db psql -U gis -c "ALTER USER gis PASSWORD '<new>'"`, edit `.env.prod`, `scripts/dc.sh up -d` |
| Rotate `REDIS_PASSWORD` | edit, `scripts/dc.sh up -d redis backend worker` |
| `TOTP_ENCRYPTION_KEY` | don't rotate casually: existing 2FA secrets can't be decrypted with a new key |
| OS updates | unattended-upgrades does security updates. Reboot when `/var/run/reboot-required` exists (containers come back by themselves) |
| Disk | `df -h /` and `docker system df`. deploy.sh prunes dangling images; old tagged images stay for rollback, so remove them with `docker image prune -a --filter "until=720h"` |
| Certificates | automatic (section 6). Check `/var/log/gis/renew.log` |
| A deploy failed | the last lines name the step and what to check; the old version is still running. Logs: `scripts/dc.sh logs --tail 100 <service>` |
| Bigger server | resize the VM in the Azure portal, set `STACK_SIZE=standard`, redeploy |

## 12. The production stack on your machine

Everything above except real certificates can be tested on `https://localhost`:

```bash
scripts/build_images.sh local dev                         # ghcr.io/local/gis-*:dev
cp .env.prod.example .env.prod.local && chmod 600 .env.prod.local
python3 scripts/check_env.py --fill-secrets .env.prod.local
#   then: DOMAIN=localhost, GHCR_OWNER=local, your provider keys, a bot token
printf 'TAG=dev\n' > .env.tag.local
python3 scripts/check_env.py --local .env.prod.local
scripts/selfsigned_cert.sh localhost
export ENV_FILE=.env.prod.local TAG_FILE=.env.tag.local
scripts/dc.sh run --rm migrate && scripts/dc.sh up -d --wait --scale bot=0
curl -k https://localhost/api/health
```

`--scale bot=0` leaves the bot out: if `.env.prod.local` has the same bot token as your dev
`.env`, the two bots would fight over Telegram updates. The prod project is named `gis-prod`,
so it never touches the dev stack's containers or volumes. Stop it with `scripts/dc.sh down`
(add `-v` to delete its data).

## 13. The superadmin

There is exactly one superadmin (a database constraint enforces it). It can open `/admin` and
use the admin commands in Telegram. Nobody can become superadmin through the website or the
API: only from a shell on the server. Full threat model: [SECURITY.md](SECURITY.md#superadmin).

**Set up (server, as deploy, in `/opt/gis`):**

```bash
scripts/admin.sh promote --email you@example.com   # the account must exist (register first)
scripts/admin.sh set-password                      # the separate admin password, asked twice
scripts/admin.sh show                              # who it is, 2FA on?, admin password set?
```

* `promote` refuses if someone else is superadmin; `--replace` hands the role over.
  `scripts/admin.sh demote` removes it (then nobody has it).
* The admin password is **not** your login password (the script refuses the same one), at
  least 16 characters, stored as an Argon2id hash in its own table. Run `set-password` again to
  change it. Keep it in your password manager next to the login password.
* The account needs **2FA** turned on (Settings), or `/admin` won't open.

Every one of these is written to the audit log (`admin_role_changed`, `admin_password_set`).

**Using `/admin`:** log in as usual (password + 2FA code), open `https://legendaxad.org/admin`
(the Admin link in the menu appears for you only), enter the **admin password and a fresh code**
from your authenticator app. The admin session lasts **30 minutes** from then, fixed (activity
doesn't extend it), and ends at logout or with Lock. For everyone else, `/admin`, every page
under it and every `/api/v1/admin/*` route answer exactly like a page that doesn't exist (404).

**Wrong admin password:** 5 failures in an hour lock `/admin` for an hour, write `admin_locked`
to the audit log and send you a Telegram alert. Wait for the hour to end. If it wasn't you,
change your login password and the admin password, and end your other sessions.

**Telegram:** from your linked Telegram account, send `/admin`, then the code from your
authenticator app (or the admin password, with `ADMIN_BOT_UNLOCK=password` in `.env.prod`).
The bot deletes that message right away and never logs it. Unlocked for 15 minutes:
`/status`, `/invite [days] [note]`, `/invites`, `/revoke <id>`, `/requests` (with Approve and
Reject buttons), `/lock`. 3 wrong codes lock it for an hour. For anyone else these commands
behave like unknown commands. New access requests arrive here as messages with Approve and
Reject buttons; Approve replies with the sign-up link to send on.

**Bot dashboard (v1.1.1).** Also after `/admin`, in your linked chat only:

| Command | What it does |
|---|---|
| `/stats` | the daily report's numbers, now |
| `/users` | all users, 8 per page, with ◀ ▶ buttons; tap one for details |
| `/user <email>` | details (role, status, 2FA, Telegram linked yes/no, sessions, alerts, watchlists, last login) with **Disable**, **Enable**, **Revoke sessions** and **Reset link** buttons |
| `/audit` | the last 20 audit events (event, time, account, IP; never the details) |
| `/broadcast <text>` | shows a preview and the number of recipients; **Confirm** queues it |

Every button that changes something asks again (**Confirm** / **Cancel**). The confirmation
is a random one-time token kept in Redis for 5 minutes (`ADMIN_CONFIRM_SECONDS`), tied to
your account; the backend checks it, so an old, forged or forwarded button does nothing.
Each action writes an audit event (`admin_user_disabled`, `admin_sessions_revoked`,
`admin_reset_link_created`, `admin_broadcast`, ...). You can't disable or reset yourself, and
there is no reset for the superadmin (use `scripts/admin.sh` and your own Settings).

*Reset link* makes a one-time link `https://<domain>/reset-password#token=...`, valid
`PASSWORD_RESET_HOURS` (24), shown once in the chat: send it to the user yourself (the site
sends no email). Opening it lets them set a new password, which logs them out everywhere.
Making a new link cancels the older one. Only a hash of the token is stored.

*Broadcast* goes to every active user with a linked Telegram who hasn't turned announcements
off (`/notify_off` in the bot, or Settings → Telegram). Messages go through the normal
notification queue at the usual rate; at most `BROADCASTS_PER_DAY` (5) a day, up to
`BROADCAST_MAX_LENGTH` (1000) characters, sent as plain text.

**Instant messages** (no `/admin` needed; to the superadmin's linked chat, each kind
switchable in `.env.prod`):

| Setting (default `true`) | Message | Repeats |
|---|---|---|
| `ADMIN_NOTIFY_SIGNUPS` | new sign-up: name, email, language | once per email per minute |
| `ADMIN_NOTIFY_ADMIN_LOGINS` | `/admin` unlocked on the website or in the bot, with the IP | once per channel and IP per 10 min |
| `ADMIN_NOTIFY_FAILED_LOGINS` | `FAILED_LOGIN_ALERT_THRESHOLD` (5) failed logins for one account or one IP within 15 min | once per account / IP per 15 min |
| `ADMIN_NOTIFY_SIGNUP_CAP` | the site-wide sign-up cap was reached | once per hour |

**Daily report** at `ADMIN_DAILY_REPORT_HOUR` (9) in `ADMIN_REPORT_TIMEZONE` (Asia/Seoul):
new and active users (24 h / 7 d, by last login), alerts created and fired, Telegram links,
notification failures, server memory / disk / swap, Redis use, the busiest minute of each
data provider, days left on the certificate and the age of the last backup. It is sent once
a day even if the worker restarts (`ADMIN_DAILY_REPORT=false` turns it off). Telegram user ids,
password hashes and secrets never appear in any of these messages.

## 14. Upgrading from v1.0.0 to v1.1.0

v1.1.0 adds one migration (superadmin role, admin password table, access requests; it only
adds things) and replaces the deploy and certificate scripts. From the Mac, as for any release:

```bash
DEPLOY_HOST=52.141.2.114 SSH_KEY=~/.ssh/gis_deploy scripts/deploy.sh v1.1.0
```

Then on the server: promote yourself and set the admin password ([section 13](#13-the-superadmin)).
Nothing in `.env.prod` has to change (`ADMIN_BOT_UNLOCK` is optional, default `totp`);
`python3 scripts/check_env.py .env.prod` still says OK. The existing certificate stays as it is;
`renew_certs.sh` from cron keeps working with the root-owned files.

## 15. Turnstile CAPTCHA (open sign-up)

With `REGISTRATION_MODE=open` anyone can create an account, so v1.1.1 puts Cloudflare
Turnstile in front of `/register` and `/request-access`. It is free and works without
moving the domain's DNS to Cloudflare.

1. In the Cloudflare dashboard: **Turnstile → Add widget**. Name it `legendaxad.org`, add the
   hostname `legendaxad.org` (and `www.legendaxad.org`), mode **Managed**, no pre-clearance.
2. Copy the **site key** and the **secret key** into `.env.prod`:

   ```ini
   REGISTRATION_MODE=open
   TURNSTILE_SITE_KEY=0x4AAAA...      # public: goes to the browser
   TURNSTILE_SECRET_KEY=0x4AAAA...    # secret: only the backend gets it
   ```

3. `python3 scripts/check_env.py .env.prod`: it refuses open sign-up without both keys, a key
   that doesn't look like one, and Cloudflare's always-pass test keys. The backend refuses to
   start in production with open sign-up and no secret key.
4. Deploy (or `scripts/dc.sh up -d web backend worker` after editing `.env.prod`).

How it works: the page loads `https://challenges.cloudflare.com/turnstile/v0/api.js`; the
Content-Security-Policy allows that origin in `script-src` and `frame-src` only when
`TURNSTILE_SITE_KEY` is set. The widget gives the form a one-time token; the backend sends it
with the secret key and the visitor's IP to Cloudflare's `siteverify` and checks the result,
the action (`register` or `access_request`) and, in production, the hostname. If Cloudflare
can't be reached the sign-up is refused with "try again later" (fail closed), never let
through. With both keys empty (development) there is no widget and no check.

**Limits** on top of the existing ones (per-IP request limits, Nginx rate limits):

| Setting | Default | When reached |
|---|---:|---|
| `SIGNUPS_PER_IP_PER_HOUR` | 5 | that IP gets 429 for the rest of the hour |
| `SIGNUPS_GLOBAL_PER_HOUR` | 50 | everybody gets "sign-ups are paused" (429) for the rest of the hour; one `signup_cap_reached` audit event and a Telegram alert to the superadmin |

Every attempt that passes the CAPTCHA counts toward the per-IP limit, whether or not an
account is created (a taken email, a bad invite); a failed CAPTCHA is refused before that. If a real wave of sign-ups hits the
cap, raise `SIGNUPS_GLOBAL_PER_HOUR` and restart the backend; if it's a bot attack, leave it
(the cap is doing its job) and consider switching back to `REGISTRATION_MODE=invite`.

**Invites in open mode:** the invite field and the admin **Invites** tab are hidden, and the
home page no longer offers "Request access". Invite links still work (the code is marked as
used), and the bot's `/invite` keeps working.

**Testing on your machine:** Cloudflare's test keys `1x00000000000000000000AA` (site) and
`1x0000000000000000000000000000000AA` (secret) always pass; `2x0000000000000000000000000000000AA`
(secret) always fails. Put them in your dev `.env`, never in `.env.prod`.

## 16. Upgrading from v1.1.0 to v1.1.1

One migration (`a7c3e9d2b4f1`: a `password_reset_tokens` table, `users.announcements_enabled`
defaulting to true, five new audit event values; it only adds things). Before deploying, add
the new settings to `.env.prod` on the server ([section 15](#15-turnstile-captcha-open-sign-up),
and the optional `ADMIN_*` settings in `.env.prod.example`), then check and deploy:

```bash
python3 scripts/check_env.py .env.prod              # on the server
DEPLOY_HOST=52.141.2.114 SSH_KEY=~/.ssh/gis_deploy scripts/deploy.sh v1.1.1   # from the Mac
```

`deploy.sh` copies the new `docker-compose.prod.yml` (which passes `TURNSTILE_SITE_KEY` to the
website). After it: open `/register` in a private window and check the Turnstile box appears,
send yourself `/stats` in the bot after `/admin`, and look for the daily report the next
morning at 09:00 KST.

**Rolling back** to v1.1.0 works without reversing the migration (v1.1.0 ignores the new
table and column). If you also run `alembic downgrade`, PostgreSQL keeps the five new
`audit_event` values (they can't be removed), which is harmless. Set `REGISTRATION_MODE=invite`
before rolling back: v1.1.0 has no CAPTCHA.

## 17. Upgrading from v1.1.1 to v1.2.0

v1.2.0 adds paper trading (a simulator with **virtual money only: no real trading, no
deposits, no prizes, no real money, ever**) and a self-service "Forgot password?" that sends
the reset link to the user's linked Telegram chat.

**The migration** (`b8d4f2a6c913`) only adds things: four tables (`paper_portfolios`,
`paper_orders`, `paper_positions`, `paper_cash_ledger`), four enum types and two
`audit_event` values (`paper_reset`, `forgot_password_requested`). It is quick and doesn't
lock existing tables. Take a backup first anyway.

1. **Backup**, on the server as `deploy`:

   ```bash
   cd /opt/gis && scripts/backup.sh && tail -3 /var/log/gis/backup.log; cat state/backup.json
   ```

   It must end without an error, with today's time in `state/backup.json`.
2. **Settings:** add to `.env.prod` (see `.env.prod.example`): `PAPER_TRADING_ENABLED=superadmin`
   and, optionally, `FORGOT_PASSWORD_MINUTES=15`, `FORGOT_PASSWORD_PER_IP_PER_HOUR=5`,
   `FORGOT_PASSWORD_PER_EMAIL_PER_HOUR=3`. Then `python3 scripts/check_env.py .env.prod`.
3. **Deploy** from the Mac: `scripts/deploy.sh v1.2.0`. It copies the new
   `docker-compose.small.yml` (the worker runs 4 jobs at once, for the new `fill_paper_orders`
   job), runs the migration, and restarts everything.
4. **Check as the superadmin** (only you see paper trading now): `/paper` shows $100,000;
   on a stock page place a small buy during NYSE hours (9:30–16:00 New York, which is
   23:30–06:00 KST, 22:30–05:00 in US summer time); it shows as pending and fills 15 minutes
   later, and the fill message arrives in Telegram. `/stats` in the bot and `/admin` show the
   paper numbers and the provider calls per minute (Finnhub must stay under 50). Try
   "Forgot password?" on `/login` with a test account that has Telegram linked.
5. **Open it to everyone:** set `PAPER_TRADING_ENABLED=on` in `.env.prod`, then
   `scripts/dc.sh up -d backend worker bot` (they read `.env.prod`; the website asks the backend,
   so it needs no restart).

**Every year:** the NYSE holiday and early-close lists (`PAPER_HOLIDAYS`, `PAPER_EARLY_CLOSES`
in `backend/app/core/config.py`) cover 2026–2028. Add the next year from
nyse.com/markets/hours-calendars before it starts (in code, or as a comma-separated list in
`.env.prod`, which replaces the whole default list). On a missing holiday, orders would wait
for a quote that doesn't come and fill at the next session's first fresh price.

**Turning it off:** `PAPER_TRADING_ENABLED=off` and `scripts/dc.sh up -d backend worker bot`.
Portfolios stay in the database, the fill job stops, the pages and bot commands answer "not
available". **Rolling back** to v1.1.1 works without reversing the migration (v1.1.1 ignores
the new tables). If you also run `alembic downgrade a7c3e9d2b4f1` (after a backup), the paper
tables are dropped; PostgreSQL keeps the two new `audit_event` values, which is harmless.
