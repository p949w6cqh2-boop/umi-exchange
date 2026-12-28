# UMI Exchange — VPS Deploy Runbook (fresh Ubuntu 24.04 droplet)

Written and verified against the **actual repo** (this checkout), not the old placeholder
runbook. Every command below has been checked line-by-line against
`docker/docker-compose.prod.yml`, `.env.example`, `docker/Caddyfile.prod`, `docker/Dockerfile`,
`config/settings/production.py`, and `scripts/`.

**Your situation (assumed by this runbook):**

- A fresh **Ubuntu 24.04** droplet; you log in as **root**.
- Nothing else is assumed. Docker, the repo, and hardening are all installed by this runbook.

> ⚠️ **CORRECTED 2026-09-11.** This preamble used to hardcode one droplet's IP and assert that the
> repo, Docker, and `harden.sh` were *already* in place. **None of that is true of a new droplet**,
> and following it left nothing at `/opt/umi-exchange`. §0.7 now installs Docker and clones the
> repo; `harden.sh` is run when §0 tells you to.

**Set your droplet's IP once**, so every command below is copy-paste:

```bash
export DROPLET_IP="203.0.113.10"    # <-- replace with YOUR droplet's real IP
```

**What the old runbook got wrong (do not reuse it):** owner `williams-umi` (real owner is
`p949w6cqh2-boop`), image `ghcr.io/your-org/...` (placeholder), domain `umifoundation.org` (not
yours), and `.env` edits against variable names that don't match `.env.example`. This runbook
replaces all of that.

---

## ⚠️ §0 — FIRST: fix the SSH lock-out risk left by harden.sh (do this before anything else)

> ✅ **FIXED IN THE SCRIPT 2026-09-11.** `harden.sh` now backs up `sshd_config`, validates the
> edited config with `sshd -t` *before* restarting, tries **both** `ssh.service` and `sshd.service`,
> and **restores the backup and exits non-zero** if it cannot restart the daemon — so it can no
> longer leave a key-only config armed against a daemon that never reloaded.
>
> **This section still applies to any host hardened with the OLD script**, and its checks are worth
> running once on a new host anyway: confirming your key is installed before you trust key-only
> login costs nothing and is the difference between a reboot and a rebuild.

`scripts/harden.sh` runs under `set -euo pipefail`. Its SSH step **was**:

```
sed -i 's/#PasswordAuthentication yes/PasswordAuthentication no/' /etc/ssh/sshd_config
sed -i 's/PasswordAuthentication yes/PasswordAuthentication no/'  /etc/ssh/sshd_config
sed -i 's/#PermitRootLogin yes/PermitRootLogin prohibit-password/' /etc/ssh/sshd_config
systemctl restart sshd        # <-- FAILS on Ubuntu 24 (unit is ssh.service)
```

Because `systemctl restart sshd` failed, `set -e` **aborted the script at that line**. Consequences:

1. `/etc/ssh/sshd_config` was **already edited**: `PasswordAuthentication no` and
   `PermitRootLogin prohibit-password` are now written to disk.
2. The SSH daemon was **not restarted**, so the *running* daemon may still be using the old
   (password-allowed) config. **The moment SSH restarts or the box reboots, key-only login
   becomes mandatory.**
3. Step 1 of the script (as it was then; since 2026-12-23 it leaves reboots off) already enabled **unattended-upgrades with automatic reboot at 02:00**
   (`Unattended-Upgrade::Automatic-Reboot "true"`). So the box can reboot on its own tonight and
   apply the new SSH config — **if your key isn't working, that reboot locks you out.**
4. Steps 5–6 of harden.sh (logwatch, sysctl kernel params) never ran. Minor; §11 finishes them.

**Fix it safely now — do NOT close your current root session until every check passes.**

**0.1 — Confirm your public key is actually installed (in your current session):**

```bash
cat /root/.ssh/authorized_keys
```

You must see **your** public key here. If this file is empty or missing, **STOP** — paste your
public key in before going further, or you will be locked out:

```bash
# only if your key is NOT already present:
mkdir -p /root/.ssh && chmod 700 /root/.ssh
echo "ssh-ed25519 AAAA...your-actual-public-key... you@laptop" >> /root/.ssh/authorized_keys
chmod 600 /root/.ssh/authorized_keys
```

**0.2 — Confirm what harden.sh wrote and that the config is valid:**

```bash
grep -E '^\s*(PasswordAuthentication|PermitRootLogin)' /etc/ssh/sshd_config
sshd -t && echo "sshd config OK"
```

Expect `PasswordAuthentication no`, `PermitRootLogin prohibit-password`, and `sshd config OK`.

**0.3 — From a SECOND terminal on your laptop, prove key login works BEFORE you restart SSH:**

```bash
ssh root@$DROPLET_IP 'echo key-login-works'
```

If that prints `key-login-works` without asking for a password, your key is good.
**If it asks for a password or fails, do NOT proceed — fix your key first (§0.1).**

**0.4 — Only after 0.3 succeeds, apply the SSH config using the correct unit name:**

```bash
systemctl restart ssh        # Ubuntu 24: the unit is ssh.service (NOT sshd.service)
systemctl status ssh --no-pager | head -5
```

**0.5 — From a THIRD fresh terminal, confirm you can still get in:**

```bash
ssh root@$DROPLET_IP 'echo still-in'
```

Keep your original session open until this prints `still-in`. Now the SSH state is consistent and
a reboot cannot lock you out (it does still take the site down until the key step: §0.8).

**0.6 — Confirm the firewall (set by harden.sh) allows the ports Caddy needs:**

```bash
ufw status verbose
```

You need `22/tcp` (or `OpenSSH`), `80/tcp`, and `443/tcp` **ALLOW**. harden.sh opens all three, so
this should already be correct. Ports 80 and 443 are required for Caddy and for Let's Encrypt's
HTTP-01 certificate challenge.

> **DigitalOcean note:** if you attached a **Cloud Firewall** to the droplet in the DO control
> panel, that is *separate* from UFW. Make sure it also allows inbound **22, 80, 443**, or TLS
> issuance and the site will fail even though UFW looks correct.

---

## §0.7 — Install Docker and get the repo onto the droplet

> ✅ **ADDED 2026-09-11.** Everything from §3 onward assumes Docker is installed and the repo is
> already at `/opt/umi-exchange`. **It never said how either got there.** On a bare Ubuntu 24.04
> droplet you reach §3 and find nothing. This section is the missing prelude, written while
> rebuilding after `docs/incidents/2026-09-05-droplet-destroyed.md`.

### Docker

```bash
curl -fsSL https://get.docker.com | sh
```

```bash
docker --version && docker compose version
```

**Both must print.** Every command in this runbook is `docker compose ...` (v2 plugin syntax);
Ubuntu's `apt install docker.io` does not reliably provide it.

### A read-only deploy key

The repo is private, so the droplet needs its own credential. Use a **deploy key** — scoped to this
one repo — not an account SSH key.

```bash
ssh-keygen -t ed25519 -f /root/.ssh/umi_deploy -N "" -C "umi-droplet-deploy"
```

```bash
cat /root/.ssh/umi_deploy.pub
```

Add that output at **GitHub → the repo → Settings → Deploy keys → Add deploy key**.

🔴 **Leave "Allow write access" UNCHECKED.** A write-capable key means anyone who roots the droplet
can push to `main`. Read-only lets the server pull and nothing else, which is the whole blast radius
a deploy host should have.

```bash
printf 'Host github.com\n  IdentityFile /root/.ssh/umi_deploy\n  IdentitiesOnly yes\n' >> /root/.ssh/config
```

```bash
ssh-keyscan github.com >> /root/.ssh/known_hosts
```

That second line pre-trusts GitHub's host key so the clone does not stop on an interactive prompt.

### Clone

```bash
git clone git@github.com:<owner>/umi-exchange.git /opt/umi-exchange
```

```bash
git -C /opt/umi-exchange log --oneline -1
```

Confirm it matches the commit you intend to deploy before going on.

> 💡 **Paste long commands one line at a time.** During the 2026-09-11 rebuild, multi-line blocks
> pasted into the terminal wrapped and silently corrupted themselves — a `sed` became
> `/ ^DEBUG=/d`, an SSH key lost its spaces, and a `$VAR` set on a skipped line expanded to empty
> and blanked `ALLOWED_HOSTS`, taking the site down. **Every command in this runbook is written to
> stand alone. Run them one at a time and read the output between each.**

---

## §0.8 — Run `harden.sh`

> ✅ **ADDED 2026-09-11.** §0 describes cleaning up *after* `harden.sh`, and §11 finishes what it
> skipped — but **no section ever told you to run it.** During the 2026-09-11 rebuild the droplet
> reached production serving live traffic with no firewall and no fail2ban, purely because no step
> said to. Ports read "closed" only because nothing happened to be listening; that is luck, not a
> control.

Do this with your current root session **open**, from a second terminal if you like — the script
restarts the SSH daemon.

```bash
bash /opt/umi-exchange/scripts/harden.sh
```

It performs six steps: unattended security upgrades (**no automatic reboot**, see below), UFW
(`deny incoming`, allowing only ssh/http/https), fail2ban for SSH, the SSH hardening in §0,
logwatch, and kernel sysctl parameters.

**Confirm all six printed, then:**

```bash
ufw status verbose
```

```bash
systemctl is-active fail2ban docker
```

🔴 **After any reboot the site stays down until you run the key step from your laptop.** Corrected
2026-12-23: this section said a reboot never needs the laptop. That was true until 2026-11-03, when the
keys moved into memory (`/run`), which a reboot clears (`docs/key-custody-design.md`, Sixth entry).

So `harden.sh` no longer lets the server reboot by itself. A server hardened before that date may still
be set to. Check it, and expect `"false"`:

```bash
apt-config dump Unattended-Upgrade::Automatic-Reboot
```

When a security patch needs a reboot, the file `/var/run/reboot-required` appears. Then:

1. Sit down with the laptop that holds the keys, at a quiet hour.
2. On the server: `reboot`.
3. When it answers again, on the laptop: `UMI_DROPLET=root@<server> scripts/deploy-with-keys.sh deploy`
4. Check the site opens. Until step 3 is done, it will not.

> ⚠️ **Known risk at step [3/6].** The fail2ban jail reads `/var/log/auth.log`, which exists only
> when `rsyslog` is installed. If the jail is invalid, `systemctl restart fail2ban` returns
> non-zero and `set -euo pipefail` aborts the script — skipping the SSH hardening and everything
> after it, exactly like the `sshd`/`ssh` unit-name bug fixed in §0. **If the script stops at
> [3/6], the steps after it did not run.** Install `rsyslog` (`apt-get install -y rsyslog`) and
> re-run.

---

## §1 — Real values you must provide

You cannot deploy without these. Fill them in as you go.

| What | Example | Notes |
|------|---------|-------|
| **Domain name** | `app.example.org` | You must own it and be able to edit DNS. Caddy gets a free Let's Encrypt cert for this name automatically. |
| **DNS A record** | `app.example.org → $DROPLET_IP` | Set this **before** launching Caddy (§6), or cert issuance fails until it propagates. |
| **`SECRET_KEY`** | *(generated in §4)* | Django signing key. Generated, never chosen. |
| **`ENCRYPTION_KEY`** | *(generated in §4)* | Fernet key for field encryption. Production **refuses to boot** if empty. |
| **`BLIND_INDEX_KEY`** | *(generated in §4)* | Separate secret for §12.3 blind indexes. Production **refuses to boot** if empty **or if it matches an encryption key**. |
| **`DB_PASSWORD`** | *(generated in §4)* | Postgres password. Generated, never chosen. |
| **GHCR token** *(only if you use Option B in §3)* | a GitHub PAT with `read:packages` | Only needed to pull the prebuilt image from a **private** GHCR package. |

Optional (leave blank to skip): SMTP mail (`EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD`), Sentry
(`SENTRY_DSN`), off-site backups (Backblaze B2 keys).

Set your domain once as a shell variable so the rest of the runbook is copy-paste:

```bash
export DOMAIN="app.example.org"     # <-- replace with YOUR real domain
```

---

## §2 — Point DNS at the droplet

In your DNS provider, add an **A record**:

```
app        A        <your droplet IP>
```

(Use the host/name that matches `$DOMAIN`. For an apex like `example.org`, use `@`.)

Verify it resolves before continuing (Caddy needs this to get a TLS cert):

```bash
dig +short "$DOMAIN"      # must print your droplet IP
```

If `dig` isn't installed: `apt-get install -y dnsutils`. Propagation can take a few minutes.

---

## §3 — Get the application image

The prod compose file ships with a **placeholder** image line:
`image: ghcr.io/your-org/umi-exchange:latest`. Pick **one** option below and point the compose
file at a real image.

### Option A — Build the image locally on the droplet (recommended: no registry dependency)

The build copies the whole repo into the image (`COPY . .`). **Your `.env` will hold secrets** and
the local `.venv` is large — create a `.dockerignore` first so neither is baked into the image:

```bash
cd /opt/umi-exchange
cat > .dockerignore <<'EOF'
.env
.env.*
.venv
.git
*.sqlite3
node_modules
__pycache__
EOF
```

Build and tag it (the canonical Dockerfile is `docker/Dockerfile`; context is the repo root):

```bash
cd /opt/umi-exchange
docker build --build-arg GIT_SHA="$(git rev-parse HEAD)" -t umi-exchange:local -f docker/Dockerfile .
```

Point the compose file at your local tag:

```bash
sed -i 's#ghcr.io/your-org/umi-exchange:latest#umi-exchange:local#' docker/docker-compose.prod.yml
grep 'image:' docker/docker-compose.prod.yml | head -1   # verify: image: umi-exchange:local
```

> **1 GB droplet?** Building `cryptography`/`psycopg` can exhaust RAM and get the build OOM-killed.
> If `docker build` dies, add temporary swap first (safe, reversible):
> ```bash
> fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
> ```
> To make it permanent: `echo '/swapfile none swap sw 0 0' >> /etc/fstab`. To remove later:
> `swapoff /swapfile && rm /swapfile` (and delete the fstab line).

### Option B — Pull the prebuilt image from GHCR

> **Paused since 2026-12-27.** Merges no longer upload an image, so what is there falls behind the code. Use Option A.

The real package is **`ghcr.io/p949w6cqh2-boop/umi-exchange`** (owner `p949w6cqh2-boop`).

If the package is **public**, no login is needed. If it's **private**, log in with a GitHub
Personal Access Token that has the `read:packages` scope:

```bash
# create the PAT at github.com → Settings → Developer settings → Personal access tokens
export GHCR_PAT="ghp_your_token_here"
echo "$GHCR_PAT" | docker login ghcr.io -u p949w6cqh2-boop --password-stdin
```

Point the compose file at the real image and pull it:

```bash
cd /opt/umi-exchange
sed -i 's#ghcr.io/your-org/umi-exchange:latest#ghcr.io/p949w6cqh2-boop/umi-exchange:latest#' docker/docker-compose.prod.yml
grep 'image:' docker/docker-compose.prod.yml | head -1   # verify the new image path
docker compose -f docker/docker-compose.prod.yml pull app
```

> If `pull` returns `denied` / `manifest unknown`, the tag doesn't exist or the package is private
> and your token lacks `read:packages`. Use Option A (build locally) instead.

---

## §4 — Configure `.env`

`.env` lives at the repo root (`/opt/umi-exchange/.env`); the compose file loads it via
`env_file: ../.env`. It is git-ignored, so your secrets never get committed.

Start from the example and fill in the real values. The commands below **generate** the three
secrets and write them with `printf` (safe for any special characters):

```bash
cd /opt/umi-exchange
cp .env.example .env
chmod 600 .env          # cp gives it the example's mode, which anyone on the box can read

# --- generate the FOUR secrets (pure python3 stdlib; no extra libs needed) ---
SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(64))')"
ENCRYPTION_KEY="$(python3 -c 'import os,base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
BLIND_INDEX_KEY="$(python3 -c 'import os,base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
DB_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"

# --- write the REQUIRED values into .env (delete any existing line, then append) ---
set_env() { sed -i "/^$1=/d" .env; printf '%s=%s\n' "$1" "$2" >> .env; }

set_env SECRET_KEY       "$SECRET_KEY"
set_env ENCRYPTION_KEY   "$ENCRYPTION_KEY"
set_env BLIND_INDEX_KEY  "$BLIND_INDEX_KEY"
set_env DB_PASSWORD      "$DB_PASSWORD"
set_env ALLOWED_HOSTS    "$DOMAIN,localhost,127.0.0.1"
set_env SITE_URL         "https://$DOMAIN"
set_env DEBUG            "False"
set_env DJANGO_SETTINGS_MODULE "config.settings.production"
set_env DEFAULT_FROM_EMAIL "Reciprocal Aid Network <noreply@$DOMAIN>"
```

**Which `.env` variables actually matter** (verified against the compose file and settings):

- **Generate (secrets):** `SECRET_KEY`, `ENCRYPTION_KEY`, `BLIND_INDEX_KEY`, `DB_PASSWORD`.
  - `SECRET_KEY` — production **refuses to start** if it's empty or the dev default.
  - `ENCRYPTION_KEY` — production **refuses to start** if empty (it would silently disable PII
    encryption). A Fernet key = 32 random bytes, url-safe-base64 encoded (what the command makes).
  - 🔴 `BLIND_INDEX_KEY` — production **refuses to start** if it is empty, **and refuses again if
    it equals any encryption key** (`production.py` lines 32 and 38). It is a *separate* secret:
    sharing one would let an encryption-key holder test name equality (§12.3 key separation).
    Generating it with its own `os.urandom(32)` call, as above, guarantees it differs.
    **This variable was missing from this section until 2026-09-11** — following the old text
    produced an `.env` that looked complete and an app that would not boot.
  - `DB_PASSWORD` — used by **both** the `db` service (`POSTGRES_PASSWORD`) **and** the app's DB
    connection string. Must be set or Postgres won't come up.
- **Set (real values):** `ALLOWED_HOSTS` (your domain — Django rejects requests otherwise when
  `DEBUG=False`), `SITE_URL` (`https://your-domain`), `DEBUG=False`,
  `DJANGO_SETTINGS_MODULE=config.settings.production`.
- **Ignore — the compose file overrides these for the app container, so `.env` values don't apply:**
  `DATABASE_URL`, `REDIS_URL`. The compose `environment:` block sets
  `DATABASE_URL=postgres://umi:<DB_PASSWORD>@db:5432/umi_exchange` and
  `REDIS_URL=redis://redis:6379/0` directly. (This also means Redis is always wired in, so the
  "production requires a shared cache" boot-guard is satisfied automatically — good.)
- **Optional:** `EMAIL_HOST_USER`+`EMAIL_HOST_PASSWORD` (production auto-switches to real SMTP the
  moment these are set), `SENTRY_DSN`, `HEALTH_CHECK_TOKEN`, the `BACKUP_*` Backblaze keys.
- **Leave commented:** `APP_DB_USER` / `APP_DB_PASSWORD` / `AUDIT_DB_APP_ROLE`. These enable the
  optional two-role hardening (app role ≠ DB owner). The default single-role setup (app connects as
  `umi`) works out of the box; see §10 if you later want the split.

Sanity-check that the three secrets are non-empty in `.env`:

```bash
grep -E '^(SECRET_KEY|ENCRYPTION_KEY|DB_PASSWORD)=' .env | sed 's/=.*/=<set>/'
```

🔴 **`.env` must be mode `600`, and there must be only one of it.** It holds the database and email
passwords and the off-site backup credential. This section had no `chmod` until 2026-11-10, and the
production server ran with `.env` readable by every user on the box until 2026-11-03.

```bash
stat -c %a .env                                        # must print 600
ls -a /opt/umi-exchange /root | grep -i '\.env'        # must print .env and .env.example, nothing else
```

Editors and hand-made backups leave copies behind (`.env.save`, `.env.bak-…`). On 2026-11-09 the
production server had four, each carrying most of the live file, and two of them still carried app
keys from before the custody rig (`docs/incidents/2026-11-08-server-off-34-hours.md`, Finding 4).
A copy is as sensitive as the file. When you need one, make it, use it, and `shred -u` it.

---

## §5 — Check the Caddy config (already correct in-repo)

> ✅ **CORRECTED 2026-09-11. This section used to tell you to rewrite `docker/Caddyfile.prod`,
> and doing that today would make things WORSE.** The shipped file has since been fixed in-repo:
> the domain is hardcoded, there is no `/static/*` block, and logs go to stdout. The replacement
> this section used to print covered **only the apex**, so writing it would silently drop
> `www.reciprocalaid.network`. Verify instead of overwrite.

The three problems this section was written for are all fixed in the committed file:

| former problem | state |
|---|---|
| `{$DOMAIN:localhost}` never set → no TLS cert for your domain | fixed — domain hardcoded, apex **and** `www` |
| `/static/*` served from an unmounted `/srv/static` → every asset 404s | fixed — block removed; the app's WhiteNoise serves `/static/` |
| file logging to an unmounted `/var/log/caddy` → Caddy fails at startup | fixed — logs to stdout (`docker compose logs caddy`) |

**Just confirm it:**

```bash
grep -E '^[a-z].* \{$' docker/Caddyfile.prod
```

Expect both names, each with its own block (`www` forwards to the other):

```
www.reciprocalaid.network {
reciprocalaid.network {
```

⚠️ **If you are deploying a DIFFERENT domain**, put your own name in both blocks and in the `redir`
line between them, and change nothing else. The `header_up X-Real-IP {remote_host}`
line is load-bearing for Django's audit-log IP hashing and rate limiting; leave it exactly as is.

🔴 **Whatever hostnames appear here must also appear in `ALLOWED_HOSTS` in `.env`.** Caddy will
happily serve a name Django then rejects with **400 Bad Request** — that exact mismatch took the
site down for several minutes during the 2026-09-11 rebuild, because `www` was in the Caddyfile
and not in `ALLOWED_HOSTS`.

### What the log keeps, and what it leaves out

The web server's log says which page was asked for, when, how long it took and how it went. It leaves
out the visitor's address, their browser, the page they came from, whatever follows a `?`, and the
private part of a link we mail. The rules are `(no_visitors)` at the top of `docker/Caddyfile.prod`, and
`config/logs.py` does the same for the app's own log. The privacy page promises this, so keep them.

PostgreSQL keeps a log too, and left alone it copies a refused save into it whole. Each `migrate` tells it to
write down the reason only (`apps/audit/database_log.py`), and says so if it may not. To check:

```bash
docker exec docker-db-1 psql -U umi -d umi_exchange -tAc 'show log_error_verbosity'   # terse
```

When a visit fails, this log shows only its status, because the reason can hold an address. `502` means
the app did not answer: `docker compose -f docker/docker-compose.prod.yml logs app --tail 100` says why.

### Loading a change while the server runs

`git pull` replaces the file on disk, but the running container keeps the old one until it restarts.
Load the new one through standard input, from `/opt/umi-exchange`:

```bash
docker exec -i docker-caddy-1 caddy reload --config - --adapter caddyfile < docker/Caddyfile.prod
```

Nobody is cut off, and a file with a mistake in it is refused while the old settings keep running
(rehearsed on Caddy 2.11.4, 2026-12-24). Check it by what it does. Open the site once, then:

```bash
docker logs --since 2m docker-caddy-1 2>&1 | grep -c 'handled request'   # above 0: visits are logged
docker logs --since 2m docker-caddy-1 2>&1 | grep -c 'remote_ip'         # 0: nobody's address is
```

🔴 **A new size limit** (`x-log-limit` in `docker/docker-compose.prod.yml`) needs the container made
again. That **deletes the log it has kept so far, for good**, and takes the site down for a few seconds,
so load the file as above first: a mistake in it is refused there, and would keep the site down here.

```bash
docker compose --env-file .env -f docker/docker-compose.prod.yml up -d --no-deps --force-recreate caddy
```

Every deploy makes the app's and the worker's containers again, so those two pick the limit up by
themselves.

---

## §6 — Launch the stack

DNS (§2) should already point at the droplet so Caddy can get its certificate.

```bash
cd /opt/umi-exchange
docker compose -f docker/docker-compose.prod.yml up -d
```

This starts five containers: `app` (gunicorn), `db` (Postgres 16), `redis`, `caddy` (TLS + reverse
proxy). Check them:

```bash
docker compose -f docker/docker-compose.prod.yml ps
```

Wait for `db` to become **healthy** and `app` to be **running** before the next step:

```bash
docker compose -f docker/docker-compose.prod.yml logs -f app     # Ctrl-C to stop tailing
```

> If `app` restart-loops with `ImproperlyConfigured: SECRET_KEY must be set...` or `ENCRYPTION_KEY
> must be set...`, your `.env` didn't get those values — recheck §4.

---

## §7 — Initialize the database, static files, and admin user

Run these **after** the containers are up. `manage.py` inside the container already runs with
`config.settings.production` (set by the compose `environment`), using the secrets from `.env`:

```bash
cd /opt/umi-exchange
C="docker compose -f docker/docker-compose.prod.yml"

# 1. Database schema
$C exec app python manage.py migrate

# 2. Collect static into WhiteNoise's STATIC_ROOT (ensures the manifest exists so
#    {% static %} tags resolve; harmless if the image already collected them)
$C exec app python manage.py collectstatic --noinput

# 3. Create your admin account (interactive — asks for username/email/password)
$C exec app python manage.py createsuperuser
```

---

## §8 — Verify

```bash
cd /opt/umi-exchange
C="docker compose -f docker/docker-compose.prod.yml"

# Django's own production audit — should report 0 issues
$C exec app python manage.py check --deploy

# Health endpoint from the droplet itself (app listens on 8000 inside the network)
$C exec app python -c "import urllib.request; print(urllib.request.urlopen(urllib.request.Request('http://localhost:8000/health/', headers={'X-Forwarded-Proto':'https'})).read())"

# Public health check over HTTPS (real cert + Caddy in front)
curl -sf "https://$DOMAIN/health/?token=$(grep -m1 '^HEALTH_CHECK_TOKEN=' .env | cut -d= -f2-)" && echo   # expect: {"status": "ok"}; the token is read from .env (ignored when HEALTH_CHECK_TOKEN is unset)
```

Then in a browser:

- `https://$DOMAIN/` loads with a valid padlock (Let's Encrypt cert) and **styled** pages
  (confirms §5 static fix worked).
- Register an account, create a community, post a need — full checklist mirrors the app's
  own `DEPLOY.md` "Verification Checklist".

> **Cert not issued yet?** `docker compose ... logs caddy` will show the ACME attempts. The usual
> causes are DNS not yet pointing at your droplet IP (§2) or port 80/443 blocked (§0.6). Caddy
> retries automatically once DNS/ports are correct.

---

## §8.1 — External uptime + SSL monitoring (UptimeRobot)

Local structured logs (in `config/settings/production.py`) capture errors on the box. For
outside-in "is it up + is the cert valid" monitoring, use **UptimeRobot** (free tier: 50 monitors,
5-min checks). It only pings the public `/health/` endpoint — **no parishioner data leaves the box**.
(Decision + rationale, incl. why not hosted Sentry/GlitchTip, is in `docs/monitoring-decision.md`.)

1. Sign up at **uptimerobot.com**, then verify an email **Alert Contact**
   (My Settings → Add Alert Contact → Email).
2. Dashboard → **+ New Monitor**:
   - **Monitor Type:** `HTTP(s)`
   - **Friendly Name:** `Reciprocal Aid Network`
   - **URL:** `https://<your DOMAIN>/health/`
   - **Monitoring Interval:** `5 minutes`
   - **Alert Contacts:** tick your email
3. **Enable the SSL / certificate-expiry alert** on the monitor (notify before expiry). Caddy
   auto-renews the Let's Encrypt cert, so this is a backstop, not the primary renewal path.
4. **Optional (recommended):** add **Keyword monitoring** — type `exists`, keyword `ok` — so a
   `200` with a broken body still alerts (the health endpoint returns `{"status": "ok"}`).
5. **Create Monitor.**

**Healthy:** the monitor shows green **Up**, pinging `/health/` every 5 min; you get an email if it
goes down or the cert nears expiry.

> `/health/` is intentionally public and unauthenticated (returns 200 without a token) so an external
> pinger can reach it. If you ever set `HEALTH_CHECK_TOKEN` in `.env`, the endpoint stops being open
> and this monitor breaks — point the monitor at the apex `/` instead, or leave the token empty.

---

## §9 — Daily backups

`scripts/backup.sh` copies the Postgres DB to `/var/backups/umi/`, zipped and **locked**. It expects
the DB container to be named **`docker-db-1`**, which is exactly what this compose project produces
(the compose project name defaults to the `docker/` directory), so it works as-is.

**The lock (since 2026-12-27).** The whole copy is locked with [age](https://github.com/FiloSottile/age)
before it is written anywhere: the dump goes through `gzip` into `age` as one stream, so only the
locked file touches a disk. An age key has two halves. The **public** half locks and is all the server
has. The other half opens, and it stays on your own computer and on paper in a safe place, never on
the server. No `age`, or no public half: the script makes no copy, says `ERROR`, and sends no
heartbeat. Setting it up, once:

On **your own computer**:

```bash
age-keygen -o backup-key.txt      # prints "Public key: age1…". This file opens every copy: print it too
```

On the **server**, with that `age1…` line:

```bash
sudo apt-get install -y age
sudo mkdir -p /var/backups/umi
echo "age1…" | sudo tee /var/backups/umi/age-recipients.txt
```

Under the key-custody rig you do not type that last line. `scripts/deploy-with-keys.sh` brings the
public half along on every deploy, and refuses one that the key on your computer could not open
(`docs/key-custody-design.md`, Tenth entry). A second line in the file is a second key, and either one
opens every copy made from then on.

**A lost key is a lost copy.** If the file and the paper are both gone, nothing opens these. So keep
both, and rehearse (§9.1): only opening one proves that the key fits.

**What is inside, once it is open.** The **designated sensitive fields** (casework narratives, Person
identity, on-behalf-of names, federation payloads) are locked a second time, with `ENCRYPTION_KEYS`.
Everything else is as it is in the database: community names, member names, account emails, the words
in an ask (`docs/ethics-and-safety.md`). So an opened copy never lands on a disk: the lines below pour
it from `age` straight into the database.

A copy whose name ends in `.sql.gz` is from before the lock and opens with `gunzip` alone. The last of
them ages out 30 days after the change.

The script reads `BACKUP_BUCKET` / `BACKUP_ACCESS_KEY` / `BACKUP_SECRET_KEY` / `BACKUP_ENDPOINT`
(plus `RETENTION_DAYS` and `BACKUP_REQUIRE_REMOTE`) from `/opt/umi-exchange/.env` itself whenever
they are not already in its environment — cron runs it with a bare environment, so this fallback
is what makes the nightly B2 upload actually happen.

1. **Run it once by hand** and confirm a locked copy appears:

   ```bash
   bash /opt/umi-exchange/scripts/backup.sh
   ls -la /var/backups/umi/                      # you should see a umi-<timestamp>.sql.gz.age
   ```

2. **Install the cron job** — `crontab -e` and add this line (daily at 03:00, logged):

   ```
   0 3 * * * /opt/umi-exchange/scripts/backup.sh >> /var/log/umi-backup.log 2>&1
   ```

   Non-interactive equivalent (appends to the current crontab):

   ```bash
   ( crontab -l 2>/dev/null; echo "0 3 * * * /opt/umi-exchange/scripts/backup.sh >> /var/log/umi-backup.log 2>&1" ) | crontab -
   ```

3. **Verify it is installed**: `crontab -l` must show the line. A backup script that was never
   scheduled looks exactly like one that works — until the day you need a dump.

4. **Keep root's session manager running**, or someone logging out can kill the nightly upload:

   ```bash
   loginctl enable-linger root
   loginctl show-user root -p Linger        # must print Linger=yes
   ```

   The aws CLI on this server is a snap, and a snap started while root has a session manager runs
   under it, even from cron. Without linger, `logind` stops that manager 10 seconds after root's
   last ssh session closes, and the upload goes with it. That is what happened to the 2026-11-10
   backup: the dump had reached B2, the log then reads `Terminated`, and no heartbeat was sent
   (`docs/incidents/2026-11-08-server-off-34-hours.md`, Finding 3). Counted on the server
   afterwards: 14 logins closed and the manager stopped 11 times before linger; 39 closed and it
   stopped 0 times after.

Off-site copies: fill `BACKUP_BUCKET` / `BACKUP_ACCESS_KEY` / `BACKUP_SECRET_KEY` /
`BACKUP_ENDPOINT` in `.env` (Backblaze B2) — `backup.sh` uploads when all three credentials are
set, and **fails loudly if they are only partially set**. The upload needs the aws CLI — on
Ubuntu 24.04 install it with `sudo snap install aws-cli --classic` (there is no `awscli` apt
package).

⚠️ **That snap command works on the droplet and NOT on the steward's laptop.** Linux Mint blocks
snapd by policy, and the recovery on 2026-09-11 hit exactly this. **On any non-snap machine — and
for pulling backups *down*, which happens on the laptop, not the droplet — use the official
installer instead. It needs no root:**

```bash
curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o /tmp/awscliv2.zip
unzip -q -o /tmp/awscliv2.zip -d /tmp/
/tmp/aws/install --install-dir "$HOME/.local/aws-cli" --bin-dir "$HOME/.local/bin"
"$HOME/.local/bin/aws" --version
```

Once B2 is provisioned, set `BACKUP_REQUIRE_REMOTE=1` in `.env` (**recommended in
production**): any night the off-site copy cannot be made then exits nonzero into
`/var/log/umi-backup.log` instead of quietly keeping a local-only backup.

### §9.1 — Rehearse the restore (an untested backup is a guess)

Taking backups and never restoring one means you find out whether they work on the day you cannot
afford to find out. `scripts/dr_sim.sh` restores into a **scratch** database and checks the result.
It refuses to run without an explicit scratch target, and refuses outright if that target is the
live database.

**On the computer that holds the key.** The server cannot open its own copies, so this is where a
rehearsal happens now. It needs Docker, `psql` (from August 2025 or later), `age` and this repository
with its Python packages. The scratch database gets a container of its own, with none of your folders in
it, and lives in memory (`--tmpfs`), so what was opened never lands on this computer's disk either. The
script tells `psql` to take the copy as data and obey nothing in it: the copy was written on another
computer, and this is the one with the key. A new Postgres knows only the user it was made with, and a
copy also names the site's own (`umi_app`), so the script makes the ones the copy names: names only,
with no password and no way to sign in.

```bash
cd ~/umi-exchange
# a database of its own, in memory, thrown away afterwards
docker run -d --name umi-scratch-pg --tmpfs /var/lib/postgresql/data -p 127.0.0.1:5439:5432 \
  -e POSTGRES_USER=umi -e POSTGRES_PASSWORD=scratch -e POSTGRES_DB=umi_scratch postgres:16-alpine
until docker exec umi-scratch-pg pg_isready -h 127.0.0.1 -U umi -q; do sleep 1; done
# last night's copy, still locked
scp root@<server>:/var/backups/umi/umi-<timestamp>.sql.gz.age ~/
# open it into the scratch database and check what is in it, asserting a known community survived
PATH="$PWD/.venv/bin:$PATH" \
DR_CONFIRM=yes-restore-into-scratch \
DR_DATABASE_URL=postgres://umi:scratch@127.0.0.1:5439/umi_scratch \
DR_BACKUP_FILE=~/umi-<timestamp>.sql.gz.age \
DR_EXPECT_SLUG=<a community's slug> \
  bash scripts/dr_sim.sh
# the scratch database holds real names now: remove it the same hour, volumes and all
docker rm -f -v umi-scratch-pg
```

**On the server**, only for a copy from before the lock, and only while there still is one:

```bash
# a scratch database to restore into — NOT the app's
# (-d postgres is required: psql defaults the dbname to the user name, and no
#  database called "umi" exists — without it this fails with FATAL: database "umi" does not exist)
docker compose --env-file .env -f docker/docker-compose.prod.yml exec -T db \
  psql -U umi -d postgres -c "CREATE DATABASE umi_scratch;"

# DR_DOCKER=1 is REQUIRED on this droplet: the stack is dockerized and the db container
# publishes no port, so without it the script looks for a host psql that isn't there.
cd /opt/umi-exchange
DR_DOCKER=1 \
DR_CONFIRM=yes-restore-into-scratch \
DR_DATABASE_URL=postgres://umi:$DB_PASSWORD@localhost:5432/umi_scratch \
DR_BACKUP_FILE=/var/backups/umi/umi-<timestamp>.sql.gz \
  bash scripts/dr_sim.sh
```

In docker mode the URL is resolved **inside the db container**, which is why the host is
`localhost` and why the *database name* is doing all the safety work: inside that container
`localhost` is the production postgres server. The script refuses outright if the target name
matches `DATABASE_URL` or the `POSTGRES_DB` in `.env`, and warns if the name does not look like a
scratch database. Defaults it assumes, all overridable: `DR_COMPOSE_FILE=docker/docker-compose.prod.yml`,
`DR_ENV_FILE=.env`, `DR_DB_SERVICE=db`, `DR_APP_SERVICE=app`.

It prints row counts, asserts the database is not empty, asserts your known community is present,
and runs `migrate --check` so a restore onto a stale schema cannot report success. **A rehearsal
from B2 is the stronger one** — it proves the off-box copy is real, not just that the dump parses.
Add `DR_BUCKET` / `DR_ACCESS_KEY` / `DR_SECRET_KEY` instead of `DR_BACKUP_FILE` to do that.

On the server, drop the scratch database afterwards: `psql -U umi -d postgres -c "DROP DATABASE
umi_scratch;"` (same `-d postgres` reason as above).

### §9.2 — Confirm old backups actually disappear

Retention is a promise in `docs/privacy-retention.md`, and an unbounded pile of backups quietly
defeats crypto-shred: a record erased from the live database still sits in every dump taken before
the erasure. Two halves, and **both** have to be checked:

```bash
# local: backup.sh prunes on every run, so a file older than RETENTION_DAYS should be gone
ls -la --time-style=long-iso /var/backups/umi/ | head
# nothing here should be older than RETENTION_DAYS (default 30)
```

**The B2 half is not automatic.** `backup.sh` never deletes anything remote — it relies on a bucket
**lifecycle rule** you must create by hand in the Backblaze console, set to the same age as
`RETENTION_DAYS`. Until that rule exists, remote backups accumulate forever. Verify it by listing
the bucket and confirming nothing predates the window:

```bash
aws s3 ls "s3://$BACKUP_BUCKET/umi-backups/" --endpoint-url "$BACKUP_ENDPOINT" | head
```

---

### §9.3 — Restore a backup into PRODUCTION (rebuilding after host loss)

§9.1 rehearses into a **scratch** database and `dr_sim.sh` refuses the live one — correct for a
rehearsal, and it means this repo could *prove* a backup works but had no written way to *use* one.
This section is that way. Written 2026-09-11 while rebuilding from
`docs/incidents/2026-09-05-droplet-destroyed.md`.

Use it when the database is empty and needs to become a known-good backup: a destroyed droplet, a
migration to new hardware, or a corruption you are rolling back from.

#### 🔴 The sequencing trap — read this before running §7

`backup.sh` runs `pg_dump -U umi umi_exchange` with **no `--clean` and no `--create`**. The dump is
plain SQL — `CREATE TABLE`, `COPY`, and `ALTER TABLE ... OWNER TO umi`. It does **not** drop
existing objects and does **not** create the database.

**So it must go into an EMPTY `umi_exchange`.** §7 step 1 is `migrate`, which creates every table —
run it first and the restore dies on *"relation already exists."*

**And it names a database user that a new server doesn't have.** Its last lines say what `umi_app`,
the user the site itself signs in as, may do. Without that user every row goes in, and then the restore
stops: *`role "umi_app" does not exist`*. So that user is made first.

⭐ **The restore makes the tables, so `migrate` comes after it, and the release script runs it.**

| | fresh install (§7) | restoring (this section) |
|---|---|---|
| 1 | `up -d` (whole stack) | `up -d db` **only** |
| 2 | `migrate` | make the site's own database user |
| 3 | `collectstatic` | **restore the dump** |
| 4 | `createsuperuser` | the release script: the keys, `migrate`, the site and its timed jobs |
| 5 | — | `collectstatic`, then the front door (`up -d caddy`) |

#### Restore

It starts from a server with the code, the image and `.env` (§0 to §4), with one difference: leave
`SECRET_KEY`, `ENCRYPTION_KEY`, `ENCRYPTION_KEYS` and `BLIND_INDEX_KEY` out of `.env`, name and all. The
release script brings the old server's keys at the end, and it refuses a server whose `.env` has its own.

Bring up only the database, so the app never sees a half-restored schema, and make the site's user in it:

```bash
cd /opt/umi-exchange
docker compose --env-file .env -f docker/docker-compose.prod.yml up -d db
until docker exec docker-db-1 pg_isready -h 127.0.0.1 -U umi -q; do sleep 1; done
# a new password for it, kept in .env, where the site looks for it
grep -q '^APP_DB_PASSWORD=.' .env || printf 'APP_DB_USER=umi_app\nAPP_DB_PASSWORD=%s\n' \
  "$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" >> .env
echo "CREATE ROLE umi_app LOGIN PASSWORD '$(grep '^APP_DB_PASSWORD=' .env | cut -d= -f2-)' NOSUPERUSER NOCREATEDB NOCREATEROLE;" \
  | docker exec -i docker-db-1 psql -U umi -d umi_exchange -v ON_ERROR_STOP=1 -q
```

What that user may do comes with the copy.

The copy is locked, and the key is on your own computer, not here. So pour it in **from there**. The
copy comes from the old server if it still answers, or from the bucket (the aws CLI in §9):

```bash
age -d -i ~/.config/umi/age-identity.txt ~/umi-<timestamp>.sql.gz.age | gunzip \
  | ssh root@<server> 'docker exec -i docker-db-1 psql -U umi -d umi_exchange -v ON_ERROR_STOP=1 -q'
```

`-i` names your key file: this instance keeps it at that path. On a day without that computer, the
identity sheet in the sealed envelope is the same key, typed into a file.

⚠️ **`ON_ERROR_STOP=1` is not optional.** Without it `psql` reports success after a partial restore,
which is the worst possible outcome: a board that looks fine and is missing rows.

#### Verify before going further

```bash
docker compose --env-file .env -f docker/docker-compose.prod.yml exec -T db \
  psql -U umi -d umi_exchange -c \
  "select (select count(*) from communities_community) communities,
          (select count(*) from communities_member) members,
          (select count(*) from accounts_user)       users;"
```

Compare against what you expect from that dump's date. Zeroes mean the restore did not land — stop
and read the psql output rather than continuing.

#### Then start the site, from the computer that holds the keys

Started by hand on the server, it refuses: its keys aren't there, and they aren't in the copy either. The
release script brings them, applies any migration newer than the dump as the owner of the tables (the
site's own user may not change them), and starts the site and its timed jobs:

```bash
UMI_DROPLET=root@<server> scripts/deploy-with-keys.sh deploy
```

**`No migrations to apply` is the expected result** when the backup came from the same release; anything
else is real and worth reading.

Then the static files, and the front door, which the script leaves alone. Back on the server:

```bash
cd /opt/umi-exchange
docker exec docker-app-1 python manage.py collectstatic --noinput
docker compose --env-file .env -f docker/docker-compose.prod.yml up -d caddy
```

Do **not** run `createsuperuser` — the restored dump already contains the accounts. The nightly copy's cron
line is not in it: add that again (§9), or the new server saves nothing.

Pasted from this page on 2026-12-27 onto a throwaway Ubuntu machine, with practice people and practice
keys: 26 seconds from the empty database to the front page over TLS.

#### About the encryption key on a rebuilt host

Done as above, the new server has the **old** keys, and only the database passwords are new. One set up
with the new keys §4 makes is safe only when the dump carries no ciphertext written under the *old* ones.
**Check before you trust it:**

```bash
# on the computer that holds the key
age -d -i ~/.config/umi/age-identity.txt <copy>.sql.gz.age | gunzip | grep -c gAAAAA   # lines with a Fernet token
```

- **`0`** — nothing in the dump is encrypted; a fresh key orphans nothing. Proceed.
- **non-zero** — those rows were encrypted under the key that died with the old host. **A new key
  cannot read them.** You need the original `ENCRYPTION_KEYS` (or the custody envelope) *before*
  restoring, or you are knowingly restoring unreadable columns. See `docs/key-custody-design.md`.

📌 `ENCRYPTION_KEYS` takes a **list, primary first**, so the recovered old key can be added
alongside a new one and `manage.py rotate_keks` re-wraps everything onto the new primary.

---

## §10 — Updates & maintenance

Because you're running a **specific image** (local build or a pinned GHCR tag), updates depend on
which option you chose in §3. Note: the shipped `scripts/deploy.sh` is written for the **GHCR
(pull)** flow and calls a non-existent `docker compose rollback` — use the explicit commands below
instead.

> ⚠️ **Once the key-custody rig is armed, the lines below are not the way to release.** An armed
> droplet's `.env` holds no keys. They are a file in its memory that the rig puts there and a restart
> clears, so after a restart the `up -d` lines start containers that find none, and production refuses
> to start. The `migrate` lines run as the site's own database user, which may not change tables.
> From then on, build here, then bring the app up **from the laptop**:
> `UMI_DROPLET=root@<droplet-ip> scripts/deploy-with-keys.sh deploy` (it also runs `migrate`), and
> run management commands inside the running container (`docker exec docker-app-1 python manage.py
> …`). The recurring sequence for the live board is `docs/deploy-runbook.md`, and the way back from a
> bad release is `docs/going-back.md`, which needs no laptop.
> The commands below are for a droplet that has not armed the rig yet.

**If you built locally (Option A):**

```bash
cd /opt/umi-exchange
git pull
bash scripts/backup.sh                                             # snapshot first
docker build --build-arg GIT_SHA="$(git rev-parse HEAD)" -t umi-exchange:local -f docker/Dockerfile .
docker compose -f docker/docker-compose.prod.yml up -d
docker compose -f docker/docker-compose.prod.yml exec app python manage.py migrate
docker compose -f docker/docker-compose.prod.yml exec app python manage.py collectstatic --noinput
```

**If you pull from GHCR (Option B):**

```bash
cd /opt/umi-exchange
git pull
bash scripts/backup.sh
docker compose -f docker/docker-compose.prod.yml pull app
docker compose -f docker/docker-compose.prod.yml up -d
docker compose -f docker/docker-compose.prod.yml exec app python manage.py migrate
docker compose -f docker/docker-compose.prod.yml exec app python manage.py collectstatic --noinput
```

> **After any `git pull`:** it will try to overwrite your edited `docker/Caddyfile.prod` and
> `docker/docker-compose.prod.yml`. If git reports a conflict or refuses to pull, re-apply the §3
> `sed` (image line) and §5 (Caddyfile) edits afterward. Consider committing them on a local branch
> so pulls rebase cleanly.

Optional audit hardening (defense-in-depth; not required for the app to run):

```bash
docker compose -f docker/docker-compose.prod.yml exec app python manage.py restrict_audit_permissions
```

Handy checks:

| Task | Command |
|------|---------|
| Container status | `docker compose -f docker/docker-compose.prod.yml ps` |
| App logs | `docker compose -f docker/docker-compose.prod.yml logs app --tail 100` |
| Caddy / TLS logs | `docker compose -f docker/docker-compose.prod.yml logs caddy --tail 100` |
| Restart all | `docker compose -f docker/docker-compose.prod.yml restart` |
| Firewall / fail2ban | `ufw status && fail2ban-client status sshd` |
| Disk space | `df -h` |

### §10.1 — Optional: the sign-up country gate (`docs/specs/geolocking.md`)

Off unless you turn it on. **Phase 0 counts; it blocks nothing.**

```bash
# one time: fetch the free DB-IP country file into the geo_data volume
docker exec docker-app-1 python manage.py refresh_geoip --dest /app/geo/dbip-country-lite.mmdb
# .env (then redeploy): count sign-up attempts per country
GEO_DB_PATH=/app/geo/dbip-country-lite.mmdb
GEO_COUNT=True
# after two weeks: read the table
docker exec docker-app-1 python manage.py geo_counts
# Phase 1, only if the table gives a reason: allow-list sign-up
GEO_ALLOWED_COUNTRIES=US
GEO_REGION_LABEL=the United States
```

Refresh monthly from host cron: `0 4 2 * * docker exec docker-app-1 python manage.py refresh_geoip`.
A failed refresh keeps the old file, and the gate fails open, so a stale or missing file blocks no
one. The about page shows DB-IP's CC BY 4.0 attribution while `GEO_DB_PATH` is set.

---

## §11 — Finish the hardening harden.sh didn't complete (optional)

harden.sh aborted after the SSH step, so its logwatch + kernel-param steps never ran. Re-running
the whole script is safe (it's idempotent) **and** now that the SSH unit issue is understood, its
`systemctl restart sshd` will still fail on Ubuntu 24 — so either re-run and ignore that one error,
or just apply the two leftover pieces directly:

```bash
# kernel hardening params (harden.sh step 6)
sysctl -w net.ipv4.conf.all.accept_source_route=0
sysctl -w net.ipv4.conf.all.accept_redirects=0
sysctl -w net.ipv4.conf.all.log_martians=1
```

(logwatch in step 5 is just daily log summaries — install with `apt-get install -y logwatch` if you
want them.)

---

## §12 — If you get locked out (recovery)

If SSH ever refuses your key and you're shut out:

1. **DigitalOcean → your droplet → Access.** There are two consoles, and they are not the same
   (corrected 2026-12-26):
   - **Launch Droplet Console** signs you in by itself, with no password. It comes in over SSH, through
     the agent DigitalOcean installs, so it can fail when the SSH settings are what broke.
   - **Recovery Console** does not use SSH, so the SSH config can't lock it out. It asks for the root
     password.

   🔴 **"Reset Root Password" restarts the server.** Once the key-custody rig is armed, a restart
   clears the keys, and the site stays down until the rig runs again from the laptop
   (`docs/going-back.md`, part 2). Press it only when nothing else gets you in, with that laptop at hand.
2. In that console, re-enable password login temporarily or fix your key:
   ```bash
   sed -i 's/^PasswordAuthentication no/PasswordAuthentication yes/' /etc/ssh/sshd_config
   systemctl restart ssh
   ```
3. Fix `/root/.ssh/authorized_keys`, then re-tighten (`PasswordAuthentication no`) and
   `systemctl restart ssh` — after re-verifying key login per §0.

---

## Appendix — every value that differs from the old (placeholder) runbook

| Old placeholder | Correct value (this repo) |
|-----------------|---------------------------|
| owner `williams-umi` | `p949w6cqh2-boop` |
| `git clone .../williams-umi/umi-exchange` | already at `/opt/umi-exchange` (skip clone) |
| image `ghcr.io/your-org/umi-exchange:latest` | build `umi-exchange:local` **or** `ghcr.io/p949w6cqh2-boop/umi-exchange:latest` |
| domain `app.umifoundation.org` | **your** domain (`$DOMAIN`) → A record to your droplet IP |
| `.env` var `generate-with-python...` (doesn't exist) | real key is `ENCRYPTION_KEY=` in `.env.example` |
| `sed` on `SITE_URL`/`ALLOWED_HOSTS`/`DEBUG` (fragile) | `set_env` helper writes the real keys safely (§4) |
| `systemctl restart sshd` | `systemctl restart ssh` (Ubuntu 24) |
| Caddyfile `{$DOMAIN:localhost}` unset | hardcoded to `$DOMAIN` (§5) — otherwise no TLS |
| Caddy `/static` from unmounted `/srv/static` | removed; WhiteNoise serves `/static` (§5) |
| Caddy file-log to unmounted `/var/log/caddy` | removed; stdout logging (§5) |
| `scripts/deploy.sh` (`docker compose rollback` — not real) | explicit update commands in §10 |
