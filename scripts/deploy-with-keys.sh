#!/usr/bin/env bash
# deploy-with-keys.sh — the key-custody deploy rig (docs/key-custody-design.md).
#
# The contract this script keeps:
#   * key material at rest is ciphertext only (age), on the laptop AND the droplet;
#   * decryption happens here, on the steward's laptop, and the plaintext travels
#     only through an ssh pipe into droplet tmpfs — a ROOT-OWNED 0700 directory,
#     /run/umi-keys, never the world-writable /dev/shm;
#   * the merged env file is shredded the moment the container is up. The key file
#     itself is NOT: the containers bind-mount it and re-read it on every restart
#     (2026-11-02, docs/key-custody-design.md Sixth entry). A deploy that never
#     reaches `up` puts back the one it found, or leaves none if there was none;
#   * the droplet's half runs on its own once it has the keys. Losing the line, or
#     closing the terminal, does not stop it (2026-12-26, Ninth entry): `follow` says
#     how it went;
#   * the repository never holds keys in any form — secrets/ is gitignored, and
#     the default ciphertext path lives OUTSIDE the repo;
#   * refuse loudly when half-armed (no identity, no recipients, no ciphertext).
#
# Modes:
#   encrypt <plaintext-env-file>   age-encrypt key material -> $UMI_KEYS_AGE (armored: printable)
#   deploy                         decrypt -> ssh -> tmpfs merge -> create the worker -> compose up
#                                  the app -> shred -> migrate -> start the worker,
#                                  then copy-ciphertext
#   follow                         watch the release that is running on the droplet, or read how the
#                                  last one ended, and finish as it does. For when the line dropped.
#                                  It shows scripts/go-back.sh too: that takes the same lock and log
#   copy-ciphertext                copy the CIPHERTEXT (never plaintext) to the droplet's backup
#                                  dir, so backup.sh carries it beside every dump, and with it the
#                                  PUBLIC half of the key, which backup.sh locks every dump to
#   check                          prove the droplet .env holds no plaintext keys
#   check --local-file <file>      same proof against a local file (used by tests)
#
# Config (env, all optional):
#   UMI_AGE_IDENTITY   age identity file        (default ~/.config/umi/age-identity.txt)
#   UMI_AGE_RECIPIENTS age recipients file      (default ~/.config/umi/age-recipients.txt)
#   UMI_KEYS_AGE       ciphertext path          (default ~/.config/umi/keys.env.age)
#   UMI_DROPLET        ssh target               (REQUIRED for deploy/check/copy-ciphertext — no default)
#   UMI_REMOTE_DIR     compose dir on droplet   (default /opt/umi-exchange)
#   UMI_REMOTE_KEYS_COPY  ciphertext copy on the droplet (default /var/backups/umi/keys.env.age)
#   DRY_RUN=1          print the plan, run nothing remote

set -euo pipefail

CONF_HOME="${HOME:-/nonexistent}"
IDENTITY="${UMI_AGE_IDENTITY:-$CONF_HOME/.config/umi/age-identity.txt}"
RECIPIENTS="${UMI_AGE_RECIPIENTS:-$CONF_HOME/.config/umi/age-recipients.txt}"
KEYS_AGE="${UMI_KEYS_AGE:-$CONF_HOME/.config/umi/keys.env.age}"
# No baked-in default. The old one named a droplet destroyed 2026-09-05 whose IP has
# returned to DigitalOcean's pool — a silent default that would deploy at a stranger.
# Checked lazily by need_droplet(), because encrypt and `check --local-file` need none.
DROPLET="${UMI_DROPLET:-}"
REMOTE_DIR="${UMI_REMOTE_DIR:-/opt/umi-exchange}"
# Outside the repo on purpose: the image is built with `COPY . .`, and .dockerignore does
# not exclude secrets/, so a copy inside the checkout would be baked into every image.
REMOTE_KEYS_COPY="${UMI_REMOTE_KEYS_COPY:-/var/backups/umi/keys.env.age}"
REMOTE_RECIPIENTS="$(dirname "$REMOTE_KEYS_COPY")/age-recipients.txt"  # where backup.sh looks for it
COMPOSE="docker compose --env-file /run/umi-keys/full.env -f docker/docker-compose.prod.yml"

# The names that must never sit in plaintext on the droplet (key-custody design).
# BASE_KEY_NAMES are the three every deploy needs. The federation key joins them
# wherever the rig looks for plaintext (check, and the deploy's .env refusal), but
# not in encrypt's sanity check: a file holding only it is still the wrong file.
BASE_KEY_NAMES='ENCRYPTION_KEYS?|BLIND_INDEX_KEY|SECRET_KEY'
KEY_NAMES="$BASE_KEY_NAMES|FEDERATION_PRIVATE_KEY"

die() { echo "ERROR: $*" >&2; exit 1; }

usage() {
  sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'  # the whole header comment, however long it grows
  exit "${1:-0}"
}

need_age() { command -v age >/dev/null || die "age binary not found (install age)"; }
need_droplet() {
  [ -n "$DROPLET" ] || die "set UMI_DROPLET=root@<droplet-ip> — there is no default (the previous one outlived its droplet)"
}

# Read a release's log to its end and exit as it did. Runs on the droplet, at the end of `deploy`
# and on its own as `follow`. The LOCK says whether a release is still running. Its process number
# cannot: a release that was killed leaves the number behind, and Linux hands numbers out again.
FOLLOW=$(cat <<'FOLLOW'
[ -f /run/umi-keys/release.log ] || { echo 'No release has run on the server since it last started.'; exit 6; }
if flock -n /run/umi-keys/release.lock true; then cat /run/umi-keys/release.log
else
  for _ in 1 2 3 4 5 6 7 8 9 10; do [ -s /run/umi-keys/release.pid ] && break; sleep 0.1; done
  tail -n +1 -s 0.2 -f --pid="$(cat /run/umi-keys/release.pid)" /run/umi-keys/release.log
fi
[ -s /run/umi-keys/release.exit ] || { echo 'The release stopped without saying how it ended: something killed it. Look before starting another: docker ps -a'; exit 7; }
exit "$(cat /run/umi-keys/release.exit)"
FOLLOW
)

# A line that has died without closing would leave the laptop waiting for ever. Ask every 15 seconds
# and give up after a minute; the release does not need the line.
LINE=(-o ServerAliveInterval=15 -o ServerAliveCountMax=4)

on_its_own() { echo "The release goes on by itself on the server, so don't start another. To see how it ends: UMI_DROPLET=$DROPLET scripts/deploy-with-keys.sh follow"; }

after_release() {
  case "$1" in
    0)
      # Every deploy refreshes the droplet's ciphertext copy, so after a key rotation the
      # next nightly backup carries the new key file without anyone remembering to.
      cmd_copy_ciphertext || die "deploy done, but the ciphertext copy failed: until 'copy-ciphertext' succeeds, backups will not carry the key file, or have no key to lock themselves with" ;;
    5) die "nothing was started: the site is already being changed" ;;
    6) die "nothing to follow" ;;
    255) die "the line to $DROPLET closed, or never opened. If a release had started: $(on_its_own)" ;;
    *) die "deploy failed — plaintext was confined to the pipe and tmpfs. The lines above say why. If the site is down, docs/going-back.md is the way back; otherwise re-run after fixing" ;;
  esac
}

cmd_follow() {
  need_droplet
  if [ "${DRY_RUN:-0}" = "1" ]; then
    echo "== DRY RUN: would read /run/umi-keys/release.log on $DROPLET to its end =="
    return 0
  fi
  local rc=0
  ssh "${LINE[@]}" "$DROPLET" "bash -c $(printf '%q' "$FOLLOW")" || rc=$?
  after_release "$rc"
}

cmd_encrypt() {
  local plain="${1:-}"
  [ -n "$plain" ] || die "usage: deploy-with-keys.sh encrypt <plaintext-env-file>"
  [ -f "$plain" ] || die "plaintext file not found: $plain"
  [ -f "$RECIPIENTS" ] || die "recipients file not found: $RECIPIENTS (age-keygen first; see docs/key-custody-design.md)"
  need_age
  grep -Eq "^($BASE_KEY_NAMES)=" "$plain" || die "$plain carries none of: ENCRYPTION_KEYS, BLIND_INDEX_KEY, SECRET_KEY — wrong file?"
  case "$plain" in
    "$PWD"/secrets/*|secrets/*) : ;;  # allowed staging spot (gitignored)
    *) : ;;
  esac
  mkdir -p "$(dirname "$KEYS_AGE")"
  # Never overwrite in place. This ciphertext can be the only copy on a laptop that loses
  # power without warning, and a cut mid-write leaves a zero-byte file (measured 2026-11-03).
  local tmp archived
  tmp=$(mktemp "$KEYS_AGE.new.XXXXXX")
  # Armored (-a): plain ASCII, so the envelope can carry it on paper as well as a USB drive.
  age -e -a -R "$RECIPIENTS" < "$plain" > "$tmp" || { rm -f "$tmp"; die "age could not encrypt $plain: nothing was replaced"; }
  sync "$tmp"
  if [ -f "$KEYS_AGE" ]; then
    # Prove the new file opens BEFORE it replaces a working one: a wrong recipients file
    # would otherwise swap the keys for a file nobody can read. A first encrypt has nothing
    # to lose, so it needs no identity.
    [ -f "$IDENTITY" ] || { rm -f "$tmp"; die "cannot check the new ciphertext without $IDENTITY: nothing was replaced"; }
    age -d -i "$IDENTITY" "$tmp" 2>/dev/null | cmp -s - "$plain" \
      || { rm -f "$tmp"; die "the new ciphertext does not open back to $plain with $IDENTITY: nothing was replaced. Check $RECIPIENTS"; }
    # Archive, never delete: old backups were taken under the old keys, so its copy has to
    # outlive them (docs/runbooks/key-rotation.md).
    archived="$KEYS_AGE.$(date +%Y%m%d-%H%M%S)"
    cp -p "$KEYS_AGE" "$archived"
    sync "$archived"
    echo "previous ciphertext kept -> $archived"
  fi
  mv -f "$tmp" "$KEYS_AGE"
  sync "$(dirname "$KEYS_AGE")"
  echo "encrypted -> $KEYS_AGE"
  echo "NOW SHRED THE PLAINTEXT: shred -u '$plain'  (ciphertext is the only copy that should remain)"
}

cmd_deploy() {
  need_droplet
  [ -f "$IDENTITY" ] || die "age identity not found: $IDENTITY — this rig deploys from the steward's laptop only"
  [ -f "$KEYS_AGE" ] || die "ciphertext not found: $KEYS_AGE (run encrypt first)"
  need_age

  # Everything the droplet runs, in one heredoc: read plaintext from stdin straight
  # into tmpfs, merge with the (key-free) .env, bring the app up, shred the merge file.
  # Plaintext never touches droplet disk; nothing is scp'd.
  # ⚠️ CHANGED 2026-12-26: only the first lines run inside the ssh session. They take the lock and
  # the keys, then start the release in a session of its own, writing to a log beside the key file,
  # and follow that log. It used to run in the ssh session to the end, and a line that closed while
  # the app was being replaced ended it there: its next echo failed, its trap shredded the keys, and
  # the site was down with nothing on the droplet that could start it.
  # The shred is also TRAPPED on exit, set before any plaintext lands: under `set -e` a
  # failed `up` used to exit before the shred line and leave the keys in tmpfs until
  # the next reboot.
  # ⚠️ CHANGED 2026-11-02: /run/umi-keys/keys.env now SURVIVES a successful deploy,
  # because the containers bind-mount it (the keys left compose's `environment:` so
  # they would stop being written to the droplet's disk in the container config).
  # Consequence, named and accepted: a REBOOT clears /run, so the containers cannot
  # start. Docker tries each ONCE, leaves it at Exited (127) and does not retry, so
  # there is NO crash loop (this comment said there was until the first real reboot,
  # 2026-11-09: docs/key-custody-design.md Eighth entry). The server stays quiet and
  # the uptime monitor is what makes it loud. Recovery is re-running this rig. The
  # availability coupling the 2026-09-11 Third entry disproved is therefore BACK BY DESIGN.
  # Then migrate, through the container that is already running. `docker exec` starts a
  # fresh process that re-reads settings, so it needs the mounted key file present —
  # which it now is, where before it relied on the container's stored environment.
  # Nothing else in the stack migrates (the image runs gunicorn only), so a deploy that
  # carries a migration served new code against the old schema until this was added.
  # The worker (2026-10-18) runs the scheduled jobs and needs the keys too, which exist
  # here only in tmpfs, so it is CREATED before the app comes up (recreating it also stops
  # the previous worker before the schema changes) and STARTED only after migrate
  # succeeds: every overdue schedule fires within seconds of a cluster starting. Its id is
  # read before the shred, because compose cannot read its env file after that.
  # A rollback can rebuild a commit whose compose file predates the worker, so the worker
  # steps run only when the file defines one. The service list is read into a variable:
  # piped into `grep -q` under pipefail, an early exit can fail the pipe on a match.
  local remote_script
  remote_script=$(cat <<REMOTE
set -euo pipefail
umask 077
# 🔴 The key file lives in a ROOT-OWNED 0700 DIRECTORY ON tmpfs, not in /dev/shm
# (changed on security review, 2026-11-02). /dev/shm is mode 1777, so any local user
# could pre-create this path — or plant a symlink at it — and root's write would land
# in a file THEY own, or wherever the symlink pointed. /run is root-owned 0755, so a
# non-root user cannot create anything in it at all.
mkdir -p /run/umi-keys
chown root:root /run/umi-keys
chmod 700 /run/umi-keys
# One release at a time. The release started below keeps this lock until it ends, whatever
# happens to the line, so one that was forgotten is not run over. The two seconds are for a
# follow that is only asking.
exec 9> /run/umi-keys/release.lock
flock -w 2 9 || { echo 'REFUSING: the site is already being changed: a release is running on the server, or someone is going back to an earlier version. Nothing was changed. To watch it: scripts/deploy-with-keys.sh follow'; exit 5; }
# Until the release has started, the staged keys are this shell's to shred.
trap 'shred -u /run/umi-keys/keys.env.new 2>/dev/null || true' EXIT
# Never write THROUGH an existing path: remove first, then create fresh.
rm -rf /run/umi-keys/{keys.env.new,keys.env.before,full.env,release.sh,release.log,release.pid,release.exit}
cat > /run/umi-keys/keys.env.new
cat > /run/umi-keys/release.sh <<'RELEASE'
set -euo pipefail
umask 077
echo \$\$ > /run/umi-keys/release.pid
keep_keys=no
swapped=no
# However this ends. The merge file and the staged keys are ALWAYS shredded. The containers
# bind-mount the live keys.env read-only and re-read it on every restart (since 2026-11-02:
# the keys left the container's environment so they would stop being written to the droplet's
# disk), so:
#   * a run refused before the swap has not touched it;
#   * a run that fails after the swap puts back the file it found. Until 2026-12-26 it shredded
#     the new one and left none, though making the worker can fail with the app still serving, and
#     that app's next restart then found no keys;
#   * a FIRST run that fails had none to put back and leaves nothing behind, which is what the
#     2026-09-28 trap was added for.
finish() {
  rc=\$?
  set +e
  shred -u /run/umi-keys/full.env /run/umi-keys/keys.env.new 2>/dev/null
  if [ "\$keep_keys" = yes ]; then
    rm -f /run/umi-keys/keys.env.before
  elif [ "\$swapped" = yes ] && [ -f /run/umi-keys/keys.env.before ]; then
    mv -f /run/umi-keys/keys.env.before /run/umi-keys/keys.env
    echo 'The release stopped before the new version was up. The key file it found is back in its place, so what was running before can still restart. Look at the site now: if it is down, docs/going-back.md is the way back.'
  elif [ "\$swapped" = yes ]; then
    shred -u /run/umi-keys/keys.env 2>/dev/null
  fi
  echo "\$rc" > /run/umi-keys/release.exit
}
trap finish EXIT
# Without this a signal could end the run with the last command's 0, and follow would call it done.
trap 'exit 143' TERM HUP INT
# Check the keys that arrived before anything changes. A failed decrypt on the laptop reaches
# here as an EMPTY stream and cat succeeds on it, and every run below recreates the app, so
# without this a bad decrypt would replace a healthy app with one that cannot boot. Names only.
for want in SECRET_KEY BLIND_INDEX_KEY 'ENCRYPTION_KEYS?'; do
  grep -Eq "^\$want=[\"']?[^\"'[:space:]]" /run/umi-keys/keys.env.new || { echo "REFUSING: the keys that arrived have no value for \$want, so the decrypt failed or the key file is incomplete. Nothing was changed."; exit 1; }
done
cd $REMOTE_DIR
grep -Eq '^($KEY_NAMES)=' .env && { echo 'REFUSING: droplet .env still carries plaintext key lines — finish the migration (docs/key-custody-design.md)'; exit 1; }
cat .env /run/umi-keys/keys.env.new > /run/umi-keys/full.env
# The image runs as a NON-ROOT user (docker/Dockerfile: USER umi), so the root-owned
# 0600 file written above is unreadable inside the container and the app would boot
# with no keys. The uid is DISCOVERED from the image, not pinned in the Dockerfile:
# changing the image's uid would orphan the named volumes it already owns
# (app_logs, geo_data, staticfiles) and that is an outage, not a hardening.
# The app's image is read from the JSON form of the compose config. NOT from
# "config --images app": Compose v5.5.1 IGNORES the service name there and prints every
# image in the file, one per line (measured on the droplet 2026-11-03, when the first real
# deploy on this rig failed on this exact line with "docker: invalid reference format").
app_image=\$($COMPOSE config --format json | python3 -c 'import json, sys; print(json.load(sys.stdin)["services"]["app"]["image"])')
app_uid=\$(docker run --rm --entrypoint id "\$app_image" -u)
case "\$app_uid" in ''|*[!0-9]*) echo "REFUSING: could not read a numeric runtime uid from the app image (got '\$app_uid')"; exit 1;; esac
# Migrations run as the database OWNER (2026-12-07). With APP_DB_USER set
# (docs/deployment-checklist.md, "Database roles") the app's own DATABASE_URL names a role
# that owns nothing, so a migrate through it could not create or alter a table, and a deploy
# carrying a migration would stop with the new code on the old schema. The owner is read
# here, as compose resolves it for the db service: compose cannot read its env file after
# the shred, and a failure here comes before anything has changed. Each part is escaped,
# since a plain substitution breaks on @ : / or % in a password. Until APP_DB_USER is set,
# this is the URL the app already uses.
owner_url=\$($COMPOSE config --format json | python3 -c 'import json, sys; from urllib.parse import quote; e = json.load(sys.stdin)["services"].get("db", {}).get("environment") or {}; u, p, d = (e.get(k) or "" for k in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB")); print("postgres://" + quote(u, safe="") + ":" + quote(p, safe="") + "@db:5432/" + quote(d, safe="") if u and p and d else "")')
[ -n "\$owner_url" ] || { echo "REFUSING: the compose config names no database owner (the db service's POSTGRES_USER, POSTGRES_PASSWORD and POSTGRES_DB), so migrations could not run as the owner. Nothing was changed."; exit 1; }
chown "\$app_uid" /run/umi-keys/keys.env.new
# Mode stays 0600 from the umask above. No chmod 400: the ':ro' on the bind mount is
# what stops the container writing its own key file, and dropping the owner's write
# bit only breaks the shred on the failure path.
services=\$($COMPOSE config --services)
if grep -qx worker <<< "\$services"; then has_worker=yes; else has_worker=no; fi
# THE SWAP. After a reboot Docker has left a DIRECTORY at this path (it creates a missing
# bind source when a container tries to start, measured 2026-11-03), and mv would move the
# file INTO it, so that goes first; rm -f alone cannot remove one, which aborted this rig.
[ ! -d /run/umi-keys/keys.env ] || rm -rf /run/umi-keys/keys.env
# The file that is there keeps a second name until the new version is up. It is linked, not moved:
# with no file at this path for even a moment, a container that restarts gets a directory instead.
[ ! -f /run/umi-keys/keys.env ] || ln -f /run/umi-keys/keys.env /run/umi-keys/keys.env.before
swapped=yes
mv -f /run/umi-keys/keys.env.new /run/umi-keys/keys.env
# --force-recreate, because compose cannot see a keys-only change: the keys left its
# environment block, so plain up -d reports the app Running and recreates nothing, leaving
# old keys in memory and the old inode in the mount while this rig reports success. Measured
# 2026-11-03 with compose --dry-run. The same dry run shows db and redis are not recreated.
[ "\$has_worker" = no ] || $COMPOSE create --force-recreate worker
$COMPOSE up -d --force-recreate app
keep_keys=yes
$COMPOSE ps app
app_id=\$($COMPOSE ps -q app || true)
worker_id=
[ "\$has_worker" = no ] || worker_id=\$($COMPOSE ps -a -q worker || true)
shred -u /run/umi-keys/full.env
echo 'tmpfs merge file shredded; the mounted key file stays while the containers live'
[ -n "\$app_id" ] || { echo 'MIGRATE FAILED: no app container after up, so nothing was migrated and the worker was not started. Check: docker ps'; exit 3; }
# As the owner read above. -e names the variable only, so docker takes its value from this
# command's environment and the password is in no argv.
DATABASE_URL="\$owner_url" docker exec -e DATABASE_URL "\$app_id" python manage.py migrate --noinput || { echo 'MIGRATE FAILED: the new app is running on a schema it does not match. The worker was left stopped, so no scheduled job runs against it. Read the error above. If the site is broken, docs/going-back.md puts the last version back. Once the error is fixed, run this release again: only it migrates as the owner of the database.'; exit 3; }
echo 'migrations applied'
if [ "\$has_worker" = no ]; then echo 'this compose file has no worker service (a commit from before 2026-10-18), so no worker was started; deploy done'; exit 0; fi
[ -n "\$worker_id" ] || { echo 'WORKER NOT STARTED: no worker container exists, so no scheduled job runs. The app is deployed and migrated. Check: docker ps -a'; exit 4; }
docker start "\$worker_id" >/dev/null || { echo 'WORKER NOT STARTED: the app is deployed and migrated, but the scheduled jobs are not running. Check: docker logs <worker container>'; exit 4; }
docker ps -a --filter "id=\$worker_id" --format '{{.Names}}: {{.Status}}'
echo 'worker started; deploy done'
RELEASE
: > /run/umi-keys/release.log
trap - EXIT
setsid bash /run/umi-keys/release.sh >> /run/umi-keys/release.log 2>&1 < /dev/null &
exec 9>&-
$FOLLOW
REMOTE
)

  if [ "${DRY_RUN:-0}" = "1" ]; then
    # One banner line (the tests run everything below it as the remote script).
    echo "== DRY RUN: would decrypt $KEYS_AGE with $IDENTITY and pipe it to the STDIN of: ssh $DROPLET bash -c <the script below>, then copy the ciphertext (never plaintext) to $DROPLET:$REMOTE_KEYS_COPY and the public half of the key to $DROPLET:$REMOTE_RECIPIENTS =="
    echo "$remote_script"
    return 0
  fi

  # The script goes in as an ARGUMENT, not on stdin. Piping the plaintext while also
  # feeding the script as a here-string makes both contend for ssh's stdin: the
  # here-string wins, `bash -s` consumes it as the script, and the script's own
  # `cat > /dev/shm/umi-keys.env` then reads an exhausted stream — so the decrypted
  # keys were silently discarded on every run from #147 until 2026-09-11.
  # printf %q quotes the script for the remote shell, leaving stdin free for the data.
  local rc=0
  trap 'printf "\n%s\n" "You stopped watching. $(on_its_own)" >&2; exit 130' INT
  age -d -i "$IDENTITY" "$KEYS_AGE" | ssh "${LINE[@]}" "$DROPLET" "bash -c $(printf '%q' "$remote_script")" || rc=$?
  trap - INT
  after_release "$rc"
}

# Binary or armored age, by the file's first bytes. Anything else, above all a plaintext
# keys file in the wrong place, is never copied anywhere.
is_age_ciphertext() {
  local head
  head=$(LC_ALL=C head -c 21 "$1" | tr -d '\0')
  [ "$head" = "age-encryption.org/v1" ] || [ "$head" = "-----BEGIN AGE ENCRYP" ]
}

# backup.sh locks every nightly copy to this file, and only the other half opens them again. So before it
# leaves: it holds nothing private, and the key in the steward's hand is one of those it locks to. Copies
# locked to a key nobody has would look exactly like good ones until the night they are needed.
check_public_half() {
  [ -s "$RECIPIENTS" ] || die "no public half at $RECIPIENTS, so the droplet keeps the one it has. Make it from the key you hold, then run copy-ciphertext again: age-keygen -y $IDENTITY > $RECIPIENTS"
  ! grep -q 'AGE-SECRET-KEY-' "$RECIPIENTS" || die "$RECIPIENTS holds the PRIVATE half of a key — refusing to copy it anywhere"
  [ ! -r "$IDENTITY" ] || grep -qxF "$(age-keygen -y "$IDENTITY")" "$RECIPIENTS" \
    || die "the key in $IDENTITY can't open what $RECIPIENTS locks — refusing to lock the backups with it. If the key is the right one, make its public half again: age-keygen -y $IDENTITY > $RECIPIENTS"
}

# Written beside the target, then renamed: a dropped connection never leaves a half file
# where backup.sh would pick it up.
copy_to_droplet() {
  local to
  to=$(printf '%q' "$2")
  ssh "${LINE[@]}" "$DROPLET" "umask 077 && mkdir -p $(printf '%q' "$(dirname "$2")") && cat > $to.tmp && mv $to.tmp $to" < "$1" \
    || die "could not copy $1 to $DROPLET:$2"
}

cmd_copy_ciphertext() {
  need_droplet
  [ -f "$KEYS_AGE" ] || die "ciphertext not found: $KEYS_AGE"
  is_age_ciphertext "$KEYS_AGE" || die "$KEYS_AGE is not age ciphertext — refusing to copy it anywhere"
  if [ "${DRY_RUN:-0}" = "1" ]; then
    echo "== DRY RUN: would copy the ciphertext (never plaintext) $KEYS_AGE to $DROPLET:$REMOTE_KEYS_COPY, and the public half $RECIPIENTS to $DROPLET:$REMOTE_RECIPIENTS, mode 600 =="
    return 0
  fi
  copy_to_droplet "$KEYS_AGE" "$REMOTE_KEYS_COPY"
  echo "ciphertext copied -> $DROPLET:$REMOTE_KEYS_COPY (backup.sh now carries it beside every dump)"
  check_public_half
  copy_to_droplet "$RECIPIENTS" "$REMOTE_RECIPIENTS"
  echo "public half copied -> $DROPLET:$REMOTE_RECIPIENTS (backup.sh locks every dump to it)"
}

cmd_check() {
  # grep -o prints only the matched "NAME=", never the value after it: a found key is named
  # on the terminal, not echoed into its scrollback.
  local rc=0
  if [ "${1:-}" = "--local-file" ]; then
    local f="${2:-}"
    [ -f "$f" ] || die "no such file: $f"
    grep -Eo "^($KEY_NAMES)=" "$f" || rc=$?
    case "$rc" in
      0) die "plaintext key material present in $f" ;;
      1) echo "clean: no plaintext key lines in $f" ;;
      *) die "could not check $f (grep exit $rc): nothing was proven" ;;
    esac
    return 0
  fi
  need_droplet
  if [ "${DRY_RUN:-0}" = "1" ]; then
    echo "== DRY RUN: would run on $DROPLET: grep -Eo '^($KEY_NAMES)=' $REMOTE_DIR/.env =="
    return 0
  fi
  # Only grep's "no match" (1) proves clean. A match (0) is key material; anything else (grep's
  # 2 for a missing .env, ssh's 255 for a refused connection) means nothing was checked. Until
  # 2026-10-13 every non-match printed "clean", including a check run on the droplet itself
  # whose ssh was refused.
  ssh "${LINE[@]}" "$DROPLET" "grep -Eo '^($KEY_NAMES)=' $REMOTE_DIR/.env" || rc=$?
  case "$rc" in
    0) die "droplet .env still carries plaintext key lines" ;;
    1) echo "clean: droplet .env holds no plaintext key material" ;;
    *) die "could not check $DROPLET:$REMOTE_DIR/.env (exit $rc): nothing was proven. Run this from the laptop, with ssh access to the droplet" ;;
  esac
}

case "${1:-}" in
  encrypt) shift; cmd_encrypt "$@" ;;
  deploy)  shift; cmd_deploy  "$@" ;;
  follow)  shift; cmd_follow ;;
  copy-ciphertext) shift; cmd_copy_ciphertext ;;
  check)   shift; cmd_check   "$@" ;;
  -h|--help|"") usage 0 ;;
  *) die "unknown mode: $1 (encrypt|deploy|follow|copy-ciphertext|check)" ;;
esac
