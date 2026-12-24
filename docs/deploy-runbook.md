# Deploy Runbook — reciprocalaid.network

How to push a merged `main` to production. Companion to `DEPLOY.md` (first-time
server setup); this is the **recurring deploy** you run after every merge you want live.

> **Updated 2026-10-08 for key custody** (`docs/key-custody-design.md`), the same change #216
> made to the reseed runbook. The droplet is now `root@157.230.185.124` (the `143.244.167.7`
> host was destroyed 2026-09-05; never ssh to it). Its `.env` holds **no keys**: they live only in
> the running app container's stored config. So step 5 brings the app up **from the laptop with
> the custody rig**, which also runs `migrate`, and any management command runs **inside the
> running container** with `docker exec`. A plain `docker compose up -d app` on the droplet starts
> a container from `.env` alone, with no keys, and production refuses to boot.
> Until this update the steps below did exactly that, and the prerequisites asked for the keys to
> be in `.env`, which the rig's `check` now proves they are not.

## Why deploy is manual

`.github/workflows/deploy.yml` runs on every push to `main`, but its **deploy job is
gated**: `if: vars.DEPLOY_ENABLED == 'true'` (default unset ⇒ **skipped**). This is a
deliberate 2026-07-16 ruling — a permanently-red deploy check on every push trains us to
ignore red, and red must mean *stop*. So a merge only:

- builds the app image and pushes it to GHCR (**Build & Push Image**, always runs), and
- **skips** the SSH-to-droplet step.

Nothing reaches production until a human runs the steps below. (The droplet also runs a
**locally built** `umi-exchange:local`, not the GHCR image — so `scripts/deploy.sh`'s
`docker compose pull app` is not the path this droplet uses. Build locally, as below.)

## Prerequisites

- SSH access to the droplet as `root@157.230.185.124` — confirm the prompt is the droplet's
  before pasting (`root@umi-droplet`; on the destroyed host it read `root@UMI-droplet`); your
  laptop is a different host, and step 5 runs there.
- The change is merged to `main` and CI is green.
- On the **laptop**: the age identity and `keys.env.age` under `~/.config/umi/` (the rig refuses
  without them), and the `umi-exchange` checkout with `scripts/deploy-with-keys.sh`.
  `SECRET_KEY`, `ENCRYPTION_KEYS` and `BLIND_INDEX_KEY` (distinct from the encryption keys) travel
  from there; production refuses to boot without all three.
- ~~`/opt/umi-exchange/.env` still carries `SECRET_KEY`, `ENCRYPTION_KEY` (or
  `ENCRYPTION_KEYS`), and `BLIND_INDEX_KEY`~~ *(pre-custody; the droplet `.env` must now hold none
  of them, and the rig refuses to deploy while it does).*

## The steps

Steps 1–4 and 6–7 run **on the droplet**; step 5 runs **on the laptop**. Read the prompt before you
paste: the droplet's is `root@umi-droplet`, the laptop's is your own (`umi@…`). **Getting onto the
droplet is a paste of its own:** paste `ssh root@157.230.185.124` alone, wait for the
`root@umi-droplet` prompt, then paste the droplet block, which starts by entering the repo.

Lines have landed on the wrong host more than one way. On 2026-10-13 the laptop's rig ran on the
droplet (`deploy` refused; `check` printed a false "clean", since fixed), and the droplet's checks,
in a block with no `ssh` line, ran on the laptop, then from `/root`, where `ps app` found no `.env`.
The fix put `ssh` at the top of each droplet block, and on 2026-10-18 that failed too: pasted as one
block, the laptop's shell runs the `ssh` line, holds every line after it, and runs them on the
laptop once you leave the droplet. The checks printed laptop errors after `exit`, and a block's
closing `exit` closed the laptop's terminal. `tests/test_runbook_paste.py` fails on any runbook
block that puts a bare `ssh` line together with other commands.

### On the droplet: steps 1–4

```bash
# 1. Connect: on the laptop, as its own paste
ssh root@157.230.185.124
```

At the `root@umi-droplet` prompt:

```bash
cd /opt/umi-exchange

# 2. Pull the merged code (fast-forwards cleanly since the PR #89 reconcile)
git pull --ff-only origin main
git rev-parse --short HEAD   # CHECK IT. Must equal the sha you are deploying.
#   Skipping or silently failing this step is the failure mode that hides best:
#   everything downstream then rebuilds and reports healthy from the OLD tree.

# 3. Back up the DB FIRST — this is your rollback point
bash scripts/backup.sh          # -> /var/backups/umi/umi-<timestamp>.sql.gz
#    expect "Remote upload verified" and the key ciphertext beside the dump

# 4. Rebuild the image. REQUIRED for any template/code change:
#    the app code is baked in via COPY (no source bind-mount, only a logs volume),
#    so pull + restart alone serves the OLD page. Unchanged layers stay cached, so
#    a no-op rebuild is fast.
#    Always pass -f docker/Dockerfile: that is the file CI's Docker Build Test and
#    the GHCR push build, so this is the image CI has actually proved. The root
#    Dockerfile is a convenience alias kept identical to it — a bare `docker build .`
#    is fine, but name the canonical one here so the two can never quietly diverge.
#    --build-arg GIT_SHA stamps the image with the commit it was built from; /health/
#    reports it, and step 7 reads it back from outside. Leave it off and /health/ says
#    "unknown", which step 7 treats as a failed deploy.
docker build --build-arg GIT_SHA="$(git rev-parse HEAD)" -t umi-exchange:local -f docker/Dockerfile .

# Leave the droplet: step 5 runs on the laptop
exit
```

### On the laptop: step 5

**5. Recreate the app and worker containers with the custody rig.** It decrypts the keys on the
laptop, pipes them to droplet tmpfs, merges them with the key-free `.env`, creates the worker (the
django-q cluster that runs every scheduled job) and brings up the app, shreds tmpfs on every exit
path, runs `migrate` inside the new app container, and only then starts the worker, so no scheduled
job runs against a schema mid-change. Never `docker compose ... up -d` on the droplet itself: those
containers read `.env` alone, have no keys, and production refuses to boot. (Pre-custody this step
was: `docker compose --env-file .env -f docker/docker-compose.prod.yml up -d app`.)

```bash
cd ~/umi-exchange                # the laptop checkout; /opt/umi-exchange exists only on the droplet
git pull --ff-only origin main   # run the merged rig, not an older copy
ls ~/.config/umi/                # must list age-identity.txt and keys.env.age
UMI_DROPLET=root@157.230.185.124 scripts/deploy-with-keys.sh deploy
UMI_DROPLET=root@157.230.185.124 scripts/deploy-with-keys.sh check
```

- **`deploy`** ends with the worker's status line (`docker-worker-1: Up ...`) and `worker started;
  deploy done`. On the way compose warns `The "ENCRYPTION_KEY" variable is not set. Defaulting to
  a blank string.` That is expected: the keys travel as the list `ENCRYPTION_KEYS`, which the app
  prefers. The same warning came with the 2026-10-01 outage, before compose passed the list on
  (`docs/key-custody-design.md`); the last line tells the two apart, because production settings
  refuse to load without a key, so `migrate` cannot run. `MIGRATE FAILED` means the new app is
  running on a schema it does not match, and the worker was left stopped: read the error, fix it,
  re-run the migrate in step 6, then `docker start docker-worker-1`; the step 3 backup is the
  fallback. `WORKER NOT STARTED` means the app is deployed and migrated but no scheduled job runs:
  read `docker logs docker-worker-1`. `age identity not found` means you are not on the laptop.
- **`check`** must end with `clean: droplet .env holds no plaintext key material`, which it prints
  only after reading the droplet's `.env` and finding no key line. `could not check` means it never
  read the file (no ssh to the droplet from where it ran, or no `.env` there): nothing was proven,
  so run it again from the laptop. A key line it finds is named, never printed, and fails the check.

### Back on the droplet: steps 6–7

```bash
ssh root@157.230.185.124         # on the laptop, as its own paste
```

At the `root@umi-droplet` prompt:

```bash
cd /opt/umi-exchange             # the compose lines below read ./.env; from /root they fail

# 6. Migrate + collect static. The rig already ran migrate, and the image collected static
#    at build time (docker/Dockerfile), so both are no-ops here; re-run them only inside
#    the RUNNING container, which holds the keys:
docker exec docker-app-1 python manage.py migrate --noinput
docker exec docker-app-1 python manage.py collectstatic --noinput

# 6b. ONLY when this deploy changed docker/Caddyfile.prod. The running web server keeps its old
#     settings until they are loaded; docs/deploy/vps-runbook.md §5 says how to check that they were.
docker exec -i docker-caddy-1 caddy reload --config - --adapter caddyfile < docker/Caddyfile.prod

# 7. Verify — and make one check prove NEW code is running.
#    On 2026-07-27 a deploy reported perfectly healthy while running the OLD tree:
#    the pull step hadn't run, and `ps app` said healthy and the site returned 200
#    the whole time, because nothing behaves differently when the code is merely
#    stale. Health and status codes cannot tell "deployed" from "believed
#    deployed". Always assert some string that ONLY exists in the new commit —
#    and get its expected count by grepping the merged tree, never from memory.
docker compose --env-file .env -f docker/docker-compose.prod.yml ps app worker   # app "healthy", worker "Up"
# The commit the live app was built from, read from outside the host. It must equal step 2's
# `git rev-parse HEAD`; "unknown" means the image was built without step 4's --build-arg, OR the
# droplet's .env holds a GIT_SHA line (even empty, as .env.example shipped until 2026-11-23): env_file
# beats the image's ENV. Check with `docker exec docker-app-1 printenv GIT_SHA`; comment the line out.
# The token comes from this droplet's .env, never typed or printed: HEALTH_CHECK_TOKEN is set here
# since 2026-11-23, and a plain /health/ answers 403, which `curl -f` turns into silence (an empty
# ?token= is ignored when the variable is unset). It proves which image is running, not that the
# image holds what you merged, so the string check below stays.
curl -sf "https://reciprocalaid.network/health/?token=$(grep -m1 '^HEALTH_CHECK_TOKEN=' .env | cut -d= -f2-)" ; echo ; git rev-parse HEAD
curl -sf https://reciprocalaid.network/about/ | grep -o "<a string you changed>"
# The worker's scheduler makes its first pass 30 seconds after the worker starts, so run these
# a minute or more after step 5; earlier, the count reads 0 (it did, 21 seconds in, on
# 2026-10-18). Above 0 ran and 0 failed means the scheduled jobs run, and the log shows each
# schedule's task. The log's times are Eastern time (the app's TIME_ZONE), not the droplet's UTC.
# Before 2026-10-22 no TIME_ZONE was set and the log printed Django's default, Chicago time: that
# day its 19:59 was 00:59 UTC, which made a healthy worker look five hours stale.
docker exec docker-app-1 python manage.py shell -c "from django_q.models import Success, Failure; print(Success.objects.count(), 'ran,', Failure.objects.count(), 'failed')"
docker logs --tail 20 docker-worker-1
```

## Rollback

**First look at what the deploy's migrations did.** If they only added nullable columns, leave the
database alone: the previous code ignores a column it does not know, so build and run the previous
commit (the last two steps below) and nothing written since is lost. `communities.0011_member_left_at`
is one of these. While the previous code runs, do not press "Reinstate" for someone who had left the
community before they were removed: it would put them back in, which the newer code does not do.

In every other case, put the database back to the step 3 dump and run the previous commit.
Anything written since that dump is lost, so decide that first. The restore runs in the `db`
container, which needs no app keys; the app comes back up from the laptop, as in step 5.

The dump has no `--clean` and no `--create` (`docs/deploy/vps-runbook.md` §9.3), so it goes into an
**emptied** database. Rehearsed on Postgres 16 on 2026-10-13 against the pre-deploy schema: the
restore line this section carried until then stopped at `role "root" does not exist` (root's shell
has no `$POSTGRES_USER`); with the user fixed, poured over the live tables, it threw 349 "already
exists" errors, **exited 0 and rolled back nothing**. The lines below exited 0 with no errors, the
row counts matched the dump, the audit table's grants survived, and the previous commit's
`migrate --check` passed.

```bash
ssh root@157.230.185.124         # on the laptop, as its own paste
```

At the `root@umi-droplet` prompt:

```bash
cd /opt/umi-exchange
# stop the app and the worker, so nothing writes while the database is replaced; the worker
# would otherwise run scheduled jobs against a half-restored database (stopping needs no keys)
docker compose --env-file .env -f docker/docker-compose.prod.yml stop app worker
# empty the database: drop it and create it again, owned by umi as the postgres image made it
docker compose --env-file .env -f docker/docker-compose.prod.yml exec -T db \
  psql -U umi -d postgres -v ON_ERROR_STOP=1 \
  -c 'DROP DATABASE umi_exchange WITH (FORCE)' -c 'CREATE DATABASE umi_exchange OWNER umi'
# restore. ON_ERROR_STOP=1 is not optional: without it a failed restore still exits 0
gunzip -c /var/backups/umi/umi-<timestamp>.sql.gz | \
  docker compose --env-file .env -f docker/docker-compose.prod.yml exec -T db \
  psql -U umi -d umi_exchange -v ON_ERROR_STOP=1
# zeroes mean the restore did not land: stop and read the psql output
docker compose --env-file .env -f docker/docker-compose.prod.yml exec -T db \
  psql -U umi -d umi_exchange -c "select (select count(*) from communities_community) communities,
  (select count(*) from accounts_user) users;"
# build the previous commit, then leave for the laptop
git checkout <previous-sha> && docker build --build-arg GIT_SHA="$(git rev-parse HEAD)" -t umi-exchange:local -f docker/Dockerfile .
exit
```

Then on the laptop. The rig brings the app and the worker back with their keys; its migrate is a
no-op, because the dump's schema is the previous commit's. A previous commit from before the worker
(2026-10-18) has no worker service: the rig says so and deploys the app alone.

```bash
cd ~/umi-exchange
UMI_DROPLET=root@157.230.185.124 scripts/deploy-with-keys.sh deploy
```

Then step 7's checks. The droplet checkout is left detached at `<previous-sha>`: run
`git checkout main` there before the next deploy's pull.

(Pre-custody the last droplet line ended `&& docker compose --env-file .env -f
docker/docker-compose.prod.yml up -d app`, which now starts the app without keys.)

## Turning on real auto-deploy (later)

Set the repo variable `DEPLOY_ENABLED=true`. From then on, **every** push to `main`
deploys itself via the workflow's SSH job (host/user/key live in repo secrets
`DEPLOY_HOST` / `DEPLOY_USER` / `DEPLOY_SSH_KEY`). This is a standing change — leave it
off while you still want a hand on the wheel per deploy.

⚠️ **Under key custody, do not turn it on as it stands.** The workflow's job runs
`scripts/deploy.sh` on the droplet, which brings the app up with a plain `compose up -d app` and no
keys, so the first automatic deploy would take production down. The age identity lives only on the
steward's laptop by design, so no workflow can decrypt the keys. Auto-deploy needs a change to the
custody design first (`docs/key-custody-design.md`), decided by the steward.
