#!/bin/bash
# UMI Exchange — Database Backup Script
# Supports local storage and optional Backblaze B2 upload.
# Schedule via cron: 0 3 * * * /opt/umi-exchange/scripts/backup.sh >> /var/log/umi-backup.log 2>&1
#
# REMOTE UPLOAD (Backblaze B2) — BACKUP_BUCKET / BACKUP_ACCESS_KEY / BACKUP_SECRET_KEY /
#   BACKUP_ENDPOINT are taken from the environment, falling back to the repo's .env
#   (cron runs this script with a bare environment, so the .env fallback is what makes
#   the nightly upload actually happen). The aws CLI on Ubuntu 24.04 is installed with
#   `sudo snap install aws-cli --classic` (there is no awscli apt package).
#   NOTE: that snap command is for THIS machine (the droplet). It does not work on a
#   laptop running Linux Mint, which blocks snapd by policy — see the root-free official
#   installer in docs/deploy/vps-runbook.md §9. Pulling backups DOWN happens there.
#   Set BACKUP_REQUIRE_REMOTE=1 in .env (recommended in production once B2 is
#   provisioned): any night the off-site copy cannot be made then exits nonzero
#   instead of quietly keeping a local-only backup.
#
# HEARTBEAT (BACKUP_HEARTBEAT_URL) — exiting nonzero is not an alert. Cron mails
#   root on a failing job and root mail ON THIS DROPLET GOES NOWHERE, so a
#   failing nightly backup is still silent. That is the same shape that let the
#   host sit destroyed for eight days: something detected the problem and told
#   nobody.
#
#   The fix cannot be "shout louder on failure", because the worst failures are
#   the ones where the script never runs at all — a dead cron, a full disk, a
#   destroyed droplet. Nothing inside this file executes to report those.
#
#   So the signal is INVERTED. This script pings the URL only on a fully
#   successful run, and the monitor alerts when the ping DOES NOT ARRIVE inside
#   its window. Absence is the alarm, which covers both a failed backup and a
#   backup that never started. Point it at an UptimeRobot heartbeat monitor (or
#   healthchecks.io) whose window is longer than one backup cycle.
#
#   The URL IS the credential — anyone holding it can forge "all clear". It is
#   therefore never echoed to the log, https is required, and it belongs in .env
#   with the B2 keys, not in the crontab line.
#
# THE LOCK — every copy is locked with age before it is written anywhere. The dump
#   goes from the database through gzip into age as one stream, so only the locked
#   file ever touches a disk, here or off-site. This machine holds the PUBLIC half
#   of the key (AGE_RECIPIENTS below), which locks and cannot open. The other half
#   lives with the steward and in the sealed envelope, never here
#   (docs/key-custody-design.md, Tenth entry; setting it up: vps-runbook.md §9).
#   No age, or no public half to lock to: no copy at all, an ERROR line and no
#   heartbeat. There is deliberately no setting that asks for an open copy.
#
# SECURITY — keys are NEVER in the dump. pg_dump captures the DATABASE only;
#   ENCRYPTION_KEYS / SECRET_KEY live in the app's env, so inside the lock the
#   designated sensitive fields are locked a second time: KEK-wrapped DEKs +
#   ciphertext, opaque without the env key (this IS crypto-shred). A copy opened
#   AND the keys together = full PII, so keep the two apart. (A defensive guard
#   below refuses to keep a dump that somehow contains a key value.)
#
# RETENTION & §5.8 ERASURE — crypto-shred deletes a record's DEK in the LIVE db.
#   A backup taken BEFORE the shred still contains that wrapped DEK + ciphertext,
#   and the KEK still exists in env — restoring it would resurrect the erased data.
#   §5.8 erasure is therefore only COMPLETE once every backup predating the shred
#   has aged out: locally after RETENTION_DAYS (below), and remotely via a B2
#   lifecycle rule on the bucket prefix (set the B2 rule's age == RETENTION_DAYS).
set -euo pipefail
umask 077  # whatever this script writes is for its own user only

# ── Configuration ──────────────────────────────────────────────────────────────
# Cron gives this script an almost-empty environment, so the B2 settings in .env
# never used to reach it — the upload was silently skipped. Fall back to the
# repo's .env for any BACKUP_* var the caller didn't provide. Do NOT `source`
# .env: it holds non-shell lines (e.g. DEFAULT_FROM_EMAIL=UMI Exchange <…>).
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${ENV_FILE:-$SCRIPT_DIR/../.env}"

# Read one KEY=value from .env (last match wins). `|| true`: a missing key or
# file must yield an empty string — grep's exit 1 would trip set -e/pipefail.
env_file_val() {
    grep -E "^${1}=" "$ENV_FILE" 2>/dev/null | tail -n 1 | cut -d= -f2- || true
}

# ${VAR-…} (no colon): a var the caller set — even set-but-empty — wins; only a
# truly unset var falls back to .env (so `BACKUP_BUCKET= bash backup.sh` still
# means "local-only this run").
BACKUP_BUCKET="${BACKUP_BUCKET-$(env_file_val BACKUP_BUCKET)}"
BACKUP_ACCESS_KEY="${BACKUP_ACCESS_KEY-$(env_file_val BACKUP_ACCESS_KEY)}"
BACKUP_SECRET_KEY="${BACKUP_SECRET_KEY-$(env_file_val BACKUP_SECRET_KEY)}"
BACKUP_ENDPOINT="${BACKUP_ENDPOINT-$(env_file_val BACKUP_ENDPOINT)}"
BACKUP_REQUIRE_REMOTE="${BACKUP_REQUIRE_REMOTE-$(env_file_val BACKUP_REQUIRE_REMOTE)}"
BACKUP_HEARTBEAT_URL="${BACKUP_HEARTBEAT_URL-$(env_file_val BACKUP_HEARTBEAT_URL)}"
RETENTION_DAYS="${RETENTION_DAYS-$(env_file_val RETENTION_DAYS)}"

BACKUP_DIR="${BACKUP_DIR:-/var/backups/umi}"
DB_CONTAINER="${DB_CONTAINER:-docker-db-1}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
TIMESTAMP=$(date +%Y%m%d-%H%M%S)
FILENAME="umi-${TIMESTAMP}.sql.gz.age"
AGE_RECIPIENTS="${AGE_RECIPIENTS:-$BACKUP_DIR/age-recipients.txt}"

# ── Preflight: the B2 credential trio must be all-set or all-empty ─────────────
#   all empty → remote upload not configured (a fresh install); noticed below.
#   all set   → remote upload configured.
#   between   → a misconfiguration that can never upload anywhere. Fail fast and
#               loud, before the dump, rather than let the nightly cron look green.
B2_SET=0
for _k in BACKUP_BUCKET BACKUP_ACCESS_KEY BACKUP_SECRET_KEY; do
    if [ -n "${!_k:-}" ]; then B2_SET=$((B2_SET + 1)); fi
done
if [ "$B2_SET" -gt 0 ] && [ "$B2_SET" -lt 3 ]; then
    echo "ERROR: B2 credentials are PARTIALLY configured — BACKUP_BUCKET, BACKUP_ACCESS_KEY and BACKUP_SECRET_KEY must be all set or all empty (checked the environment, then $ENV_FILE). Remote upload can never work like this; fix .env."
    exit 1
fi
if [ "$B2_SET" -eq 0 ] && [ "${BACKUP_REQUIRE_REMOTE:-}" = "1" ]; then
    echo "ERROR: BACKUP_REQUIRE_REMOTE=1 but no B2 credentials are configured (BACKUP_BUCKET/BACKUP_ACCESS_KEY/BACKUP_SECRET_KEY empty in the environment and $ENV_FILE) — refusing to call a local-only backup a success."
    exit 1
fi

# Heartbeat preflight. Validate the URL BEFORE doing any work: a bad heartbeat
# URL discovered at the end means the backup ran and still cannot report, which
# is the state this whole feature exists to remove.
if [ -n "${BACKUP_HEARTBEAT_URL:-}" ]; then
    case "$BACKUP_HEARTBEAT_URL" in
        https://*) ;;
        http://*)
            # The URL is a bearer token. Over plaintext it is observable, and
            # anyone who observes it can forge "all clear" forever after.
            echo "ERROR: BACKUP_HEARTBEAT_URL must be https — a plaintext heartbeat URL is a forgeable all-clear."
            exit 1
            ;;
        *)
            echo "ERROR: BACKUP_HEARTBEAT_URL is set but is not a URL (expected https://…)."
            exit 1
            ;;
    esac
else
    # Deliberately a NOTICE on every run, not a one-time setup hint: while this
    # is unset, a failing or never-running backup reaches nobody, and that gap
    # should be visible in the log rather than remembered.
    echo "NOTICE: BACKUP_HEARTBEAT_URL not set — a failed or skipped backup will alert NOBODY. Set it in .env."
fi

# Lock preflight. Whether tonight's copy CAN be locked is settled before the database is read.
if ! command -v age &> /dev/null; then
    echo "ERROR: age is not installed, so the copy cannot be locked, and an open one is never made (Ubuntu and Debian: sudo apt-get install -y age)."
    exit 1
fi
if [ ! -s "$AGE_RECIPIENTS" ]; then
    echo "ERROR: no public key at $AGE_RECIPIENTS, so there is nothing to lock the copy to, and an open one is never made. Put the PUBLIC half of the key there, one line starting age1 (docs/deploy/vps-runbook.md §9)."
    exit 1
fi
if grep -q 'AGE-SECRET-KEY-' "$AGE_RECIPIENTS"; then
    echo "ERROR: $AGE_RECIPIENTS holds the PRIVATE half of a key. That half opens every copy and must never be on this machine. Take it off, make a new key on your own computer, and put only its public half here (docs/deploy/vps-runbook.md §9)."
    exit 1
fi
if ! age -R "$AGE_RECIPIENTS" < /dev/null > /dev/null; then
    echo "ERROR: age cannot lock to $AGE_RECIPIENTS; its own words are just above. No copy was made."
    exit 1
fi

mkdir -p "$BACKUP_DIR"

echo "[$(date)] Starting backup..."

# Dump database (works both inside and outside Docker)
if command -v docker &> /dev/null && docker ps -q --filter "name=$DB_CONTAINER" | grep -q .; then
    DUMP=(docker exec "$DB_CONTAINER" pg_dump -U umi umi_exchange)
elif command -v pg_dump &> /dev/null; then
    DUMP=(pg_dump "${DATABASE_URL:-umi_exchange}")
else
    echo "ERROR: Neither docker nor pg_dump available."
    exit 1
fi

# Once the copy is locked, this machine cannot look inside it any more. So the two questions about what
# is in it are asked while the dump goes past, and the dump comes out as it went in:
#   3: does it hold a key value? The keys are env, never db; a copy that carried one would defeat
#      crypto-shred. awk reads them from its environment, never from argv, where `ps` would show them.
#   4: does it stop before pg_dump's own last words? Then it is not whole, whatever the exit code said.
look_through() {
    LC_ALL=C awk '
        BEGIN { keys = split("ENCRYPTION_KEY ENCRYPTION_KEYS SECRET_KEY", key, " ") }
        {
            print
            for (i = 1; i <= keys; i++)
                if (ENVIRON[key[i]] != "" && index($0, ENVIRON[key[i]])) found = key[i]
            if ($0 == "-- PostgreSQL database dump complete") last_words = NR
        }
        END {
            if (found) { print "ERROR: the value of " found " is inside the dump." > "/dev/stderr"; exit 3 }
            if (!last_words || NR - last_words > 10) exit 4
        }'
}

PART="$BACKUP_DIR/$FILENAME.part"
trap 'rm -f "$PART"' EXIT
set +e
"${DUMP[@]}" | look_through | gzip | age -R "$AGE_RECIPIENTS" > "$PART"
WENT=("${PIPESTATUS[@]}")
set -e

# Read from the far end: a step that breaks takes the ones before it down with it.
WRONG=""
if [ "${WENT[3]}" -ne 0 ] || [ "${WENT[2]}" -ne 0 ]; then WRONG="it could not be locked or written (is the disk full?)"
elif [ "${WENT[1]}" -eq 3 ]; then WRONG="refusing to keep a key-bearing backup"
elif [ "${WENT[0]}" -ne 0 ]; then WRONG="the database dump failed (exit ${WENT[0]})"
elif [ "${WENT[1]}" -ne 0 ]; then WRONG="the dump is not whole: it stops before its own last line"
elif [ "$(LC_ALL=C head -c 21 "$PART" | tr -d '\0')" != "age-encryption.org/v1" ]; then WRONG="what came out is not locked"
fi
if [ -n "$WRONG" ]; then
    echo "ERROR: no copy was kept tonight: $WRONG."
    exit 1
fi
mv "$PART" "$BACKUP_DIR/$FILENAME"

SIZE=$(du -h "$BACKUP_DIR/$FILENAME" | cut -f1)
echo "[$(date)] Local backup, locked: $BACKUP_DIR/$FILENAME ($SIZE)"

# The key file travels with the dump (docs/key-custody-design.md, Fifth entry). A dump's
# sensitive columns are wrapped under the keys that were current when it was taken, so
# every dump keeps a dated copy of the age CIPHERTEXT beside it and ages out with it.
# The identity that opens it never comes here: it stays on the steward's laptop and in
# the sealed envelope. deploy-with-keys.sh copies the ciphertext here on every deploy.
KEYS_CIPHERTEXT="${KEYS_CIPHERTEXT:-$BACKUP_DIR/keys.env.age}"
KEYS_COPY=""
if [ -f "$KEYS_CIPHERTEXT" ]; then
    # Positive check, binary or armored age: anything else (above all a plaintext keys
    # file left here by mistake) is never copied or uploaded.
    _head=$(LC_ALL=C head -c 21 "$KEYS_CIPHERTEXT" | tr -d '\0')
    if [ "$_head" != "age-encryption.org/v1" ] && [ "$_head" != "-----BEGIN AGE ENCRYP" ]; then
        echo "ERROR: $KEYS_CIPHERTEXT is not age ciphertext — refusing to copy or upload it. If it holds plaintext keys, shred it now, then re-run deploy-with-keys.sh copy-ciphertext."
        exit 1
    fi
    KEYS_COPY="umi-${TIMESTAMP}.keys.env.age"
    # A plain cp, not cp -p: the copy must carry TODAY's mtime, or a key file older than
    # RETENTION_DAYS would be pruned below on the very night it was copied.
    cp "$KEYS_CIPHERTEXT" "$BACKUP_DIR/$KEYS_COPY"
    chmod 600 "$BACKUP_DIR/$KEYS_COPY"
    echo "[$(date)] Key file (ciphertext) kept beside the dump: $BACKUP_DIR/$KEYS_COPY"
else
    echo "NOTICE: no key file at $KEYS_CIPHERTEXT — this dump's encrypted fields can be restored only with the steward's own copy of the keys. Run deploy-with-keys.sh copy-ciphertext from the laptop."
fi

# Optional: Upload to Backblaze B2 (S3-compatible). Use a SCOPED B2 application
# key — write access to THIS bucket/prefix only, never the master key.
# Every way this leg can silently not happen must say so on stdout — a local-only
# backup that looks like a success is how prod ran 11 days without an off-site copy.
if [ "$B2_SET" -eq 3 ]; then
    if ! command -v aws &> /dev/null; then
        if [ "${BACKUP_REQUIRE_REMOTE:-}" = "1" ]; then
            echo "ERROR: B2 credentials are set but the aws CLI is not installed — remote upload impossible (Ubuntu 24.04: sudo snap install aws-cli --classic). BACKUP_REQUIRE_REMOTE=1, so this is fatal."
            exit 1
        fi
        echo "WARNING: aws CLI not installed; skipping remote upload — this backup exists on this machine ONLY (Ubuntu 24.04: sudo snap install aws-cli --classic)."
    else
        REMOTE_KEY="umi-backups/$FILENAME"
        # Region must match the bucket. This project's bucket lives in us-east-005;
        # a wrong region here fails the upload, so set BACKUP_ENDPOINT in .env explicitly.
        ENDPOINT="${BACKUP_ENDPOINT:-https://s3.us-east-005.backblazeb2.com}"
        # Pass the scoped key explicitly (command-scoped env) so it never leaks wider.
        if AWS_ACCESS_KEY_ID="$BACKUP_ACCESS_KEY" AWS_SECRET_ACCESS_KEY="$BACKUP_SECRET_KEY" \
            aws s3 cp "$BACKUP_DIR/$FILENAME" "s3://$BACKUP_BUCKET/$REMOTE_KEY" \
            --endpoint-url "$ENDPOINT" --sse AES256 --only-show-errors; then
            # Verify the object is really there before trusting the backup.
            if AWS_ACCESS_KEY_ID="$BACKUP_ACCESS_KEY" AWS_SECRET_ACCESS_KEY="$BACKUP_SECRET_KEY" \
                aws s3api head-object --bucket "$BACKUP_BUCKET" --key "$REMOTE_KEY" \
                --endpoint-url "$ENDPOINT" > /dev/null 2>&1; then
                echo "[$(date)] Remote upload verified: s3://$BACKUP_BUCKET/$REMOTE_KEY (SSE-B2)"
            else
                echo "ERROR: B2 upload could not be verified (head-object failed)."
                exit 1
            fi
        else
            echo "ERROR: B2 upload failed."
            exit 1
        fi
        # The key file goes up beside the dump, verified the same way.
        if [ -n "$KEYS_COPY" ]; then
            KEYS_REMOTE="umi-backups/$KEYS_COPY"
            if AWS_ACCESS_KEY_ID="$BACKUP_ACCESS_KEY" AWS_SECRET_ACCESS_KEY="$BACKUP_SECRET_KEY" \
                aws s3 cp "$BACKUP_DIR/$KEYS_COPY" "s3://$BACKUP_BUCKET/$KEYS_REMOTE" \
                --endpoint-url "$ENDPOINT" --sse AES256 --only-show-errors \
                && AWS_ACCESS_KEY_ID="$BACKUP_ACCESS_KEY" AWS_SECRET_ACCESS_KEY="$BACKUP_SECRET_KEY" \
                aws s3api head-object --bucket "$BACKUP_BUCKET" --key "$KEYS_REMOTE" \
                --endpoint-url "$ENDPOINT" > /dev/null 2>&1; then
                echo "[$(date)] Key file (ciphertext) uploaded beside the dump: s3://$BACKUP_BUCKET/$KEYS_REMOTE"
            else
                echo "ERROR: the key file (ciphertext) could not be uploaded or verified beside the dump."
                exit 1
            fi
        fi
    fi
else
    # B2_SET is 0 here (partial config already failed in preflight; REQUIRE_REMOTE
    # with no creds too). A fresh install lands here — notice, not error.
    echo "NOTICE: remote (B2) upload NOT configured — this backup exists on this machine ONLY. Set BACKUP_BUCKET/BACKUP_ACCESS_KEY/BACKUP_SECRET_KEY in .env for off-site copies."
fi

# Rotate old backups. Copies made before the lock (2026-12-27) end in .sql.gz and go the same way, and
# so does what a killed run may have left half made.
DELETED=$(find "$BACKUP_DIR" \( -name "umi-*.sql.gz" -o -name "umi-*.sql.gz.age" -o -name "umi-*.keys.env.age" -o -name "umi-*.part" \) -mtime +"$RETENTION_DAYS" -delete -print | wc -l)
echo "[$(date)] Cleaned $DELETED backups older than $RETENTION_DAYS days."
echo "[$(date)] Backup complete."

# ── Heartbeat ────────────────────────────────────────────────────────────────
# LAST statement in the file, on purpose. `set -e` means any earlier failure has
# already exited, so reaching this line is itself the proof that the dump ran,
# the key-leak guard passed, the off-site copy was verified and rotation ran.
# Anything less than a complete success must NOT ping, or the monitor goes green
# on a broken night.
#
# A heartbeat that cannot be delivered must never fail a backup that worked — the
# tail would be wagging the dog — so the curl is non-fatal. It is still LOUD:
# every outcome writes a line, because a silently-skipped heartbeat is the exact
# defect this feature was added to remove, reproduced one layer up.
#
# The URL is never printed. See the header: it is a credential, and a log line
# carrying it hands over the ability to forge "all clear".
if [ -n "${BACKUP_HEARTBEAT_URL:-}" ]; then
    if command -v curl > /dev/null 2>&1; then
        if curl -fsS -m 15 --retry 2 --retry-delay 3 -o /dev/null "$BACKUP_HEARTBEAT_URL" 2>/dev/null; then
            echo "[$(date)] Heartbeat sent."
        else
            echo "WARNING: backup SUCCEEDED but the heartbeat could not be delivered — the monitor will alert as if this backup failed. Check the monitor before assuming data loss."
        fi
    else
        echo "WARNING: BACKUP_HEARTBEAT_URL is set but curl is not installed — no heartbeat was sent."
    fi
fi
