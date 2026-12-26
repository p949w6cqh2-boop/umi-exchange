#!/usr/bin/env bash
# go-back.sh — put the site back on the version that ran before. Runs ON THE SERVER and needs no laptop.
#
#   scripts/go-back.sh              look, say what it would do, ask, then do it
#   scripts/go-back.sh <version>    the same, to one saved version: a commit, or a name from its list
#   --yes                           don't ask
#   --anyway                        go on though the older version could not be tried, or the database no
#                                   longer fits it. For someone who knows why
#
# docs/going-back.md is the page for the person running it. What this stands on:
#   * the keys are a file in the server's memory, /run/umi-keys/keys.env, that both containers mount. It
#     stays after a release and is gone after a restart. While it is there, this server can start any
#     version it has an image of; without it, only the laptop can (scripts/deploy-with-keys.sh deploy);
#   * a release saves the version it replaces as umi-exchange:rollback-<commit> (docs/deploy-runbook.md,
#     step 3b);
#   * once told yes, the change runs on its own: a window that closes, or Ctrl-C, does not stop it. It
#     holds the lock a release holds and adds to the log a release writes, so
#     `scripts/deploy-with-keys.sh follow` on the laptop shows either one.
# It never touches the database, the key file or the checkout.
set -euo pipefail
umask 077
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export TZ=America/New_York # the site's own clock (TIME_ZONE in config/settings/base.py)

HERE=/run/umi-keys
KEYS=$HERE/keys.env
WAIT=120
ANSWER=300 # how long it waits for a yes; docs/going-back.md says five minutes
COMPOSE=(docker compose --env-file .env -f docker/docker-compose.prod.yml)
STATE='{{.Image}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}'
ENVS='{{range .Config.Env}}{{println .}}{{end}}'

ok() { echo "ok  $*"; }
note() { echo "--  $*"; }
stop() {
  printf '\nSTOPPED. Nothing was changed.\n'
  printf '%s\n' "$@"
  exit 1
}

id_of() { docker image inspect -f '{{.Id}}' "umi-exchange:$1" 2>/dev/null || true; }
commit() { sed -n 's/^GIT_SHA=//p' | cut -c1-8; }
commit_of() { docker image inspect -f "$ENVS" "$1" 2>/dev/null | commit || true; }
made() { docker image inspect -f '{{.Created}}' "$1" 2>/dev/null || true; }
built() { # ", built <when>", or nothing when that image is not on this server any more
  local at
  at=$(made "$1")
  [ -z "$at" ] || date -d "$at" '+, built %a %b %-d, %-I:%M %p'
}
how() { # the site's state, in words
  case "$1 $2" in
    "running healthy") echo "It is running, and well." ;;
    "running starting") echo "It is running, and has not said yet whether it is well." ;;
    "running "*) echo "It is running, but not well." ;;
    *) echo "It is not running." ;;
  esac
}
names() { docker image ls umi-exchange --format '{{.Tag}}' | grep -E '^(rollback|kept)-' || true; }
saved() { # "<when it was built> <name>", newest first
  for t in $(names); do echo "$(made "umi-exchange:$t") $t"; done | sort -r
}
list() {
  echo "Saved on this server, newest first:"
  saved | head -6 | while read -r _ t; do echo "  $(commit_of "umi-exchange:$t")$(built "umi-exchange:$t")  ($t)"; done
}

# ── The second half: the change itself. The first half starts it, in a session of its own. ──
change() {
  local to=$1 target=$2 version=$3 newest kept t out started now status health
  echo $$ > "$HERE/release.pid"
  trap 'echo $? > "$HERE/release.exit"' EXIT
  trap 'exit 143' TERM HUP INT # or a signal could end this with the last command's 0
  # The newer image keeps a name. This server drops an image that nothing names any more.
  newest=$(id_of local) kept=
  if [ -n "$newest" ]; then
    for t in $(names); do if [ "$(id_of "$t")" = "$newest" ]; then kept=$t; fi; done
    if [ -z "$kept" ]; then
      kept=kept-$(commit_of "$newest")
      [ "$kept" != kept- ] && [ -z "$(id_of "$kept")" ] || kept=${kept%-}-$(date +%m%d-%H%M%S)
      docker tag umi-exchange:local "umi-exchange:$kept"
    fi
  fi
  docker tag "umi-exchange:$to" umi-exchange:local
  out=$("${COMPOSE[@]}" up -d --no-deps --force-recreate app worker 2>&1) || {
    printf '%s\n\n' "$out"
    echo "That did not work, and the lines above say why. The site may be down."
    echo "The version from before is still here, as $kept."
    exit 1
  }
  echo "$version is started. Waiting for it to say it is well."
  started=$SECONDS now='' status='' health=''
  while :; do
    read -r now status health < <(docker inspect -f "$STATE" "$("${COMPOSE[@]}" ps -a -q app 2>/dev/null | head -1)") || true
    [ "$now" = "$target" ] && [ "$health" = healthy ] && break
    if [ $((SECONDS - started)) -ge "$WAIT" ]; then
      echo
      echo "$version was started, but it has not said it is well (${health:-$status})."
      echo "Look at the site. If it is down, read:  docker logs --tail 40 docker-app-1"
      echo "The version from before is still here:   scripts/go-back.sh $kept"
      exit 1
    fi
    sleep 1
  done
  ok "the site is running $version"
  read -r _ status _ < <(docker inspect -f "$STATE" "$("${COMPOSE[@]}" ps -a -q worker 2>/dev/null | head -1)") || true
  if [ "$status" = running ]; then ok "its timed jobs are running"
  else note "but its timed jobs are not. Tell whoever makes your releases: docker logs docker-worker-1"; fi
  echo
  echo "DONE. Open the site and look."
  echo "To undo this: scripts/go-back.sh $kept"
}
if [ "${1:-}" = --change ]; then shift; change "$@"; exit 0; fi

# ── The first half: look, say, ask. ──
yes=no anyway=no want=
for a in "$@"; do
  case "$a" in
    --yes) yes=yes ;;
    --anyway) anyway=yes ;;
    -h | --help) sed -n '2,/^set /p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0 ;;
    -*) echo "I don't know $a. See: scripts/go-back.sh --help"; exit 2 ;;
    *) want=$a ;;
  esac
done

echo "This looks first, and changes nothing until you type yes."
echo
trap 'stop "You pressed Ctrl-C."' INT

# A FILE, not just something with that name: after a restart Docker leaves a FOLDER here, which exists and
# is not empty as far as the shell can tell. And before any docker call, because one would make the folder.
[ -f "$KEYS" ] || stop \
  "The keys are not on this server, so nothing here can start the site. That happens when the server" \
  "restarts. Only the laptop can bring the site back: docs/going-back.md, part 2." \
  "(If this IS the laptop: this runs on the server.)"
ok "the keys are on this server"

exec 9>> "$HERE/release.lock" # held until the change below has ended
flock -n 9 || stop "The site is already being changed: a release is running, or this is. Give it five minutes," \
  "look at the site, then try again. To watch it: tail -f $HERE/release.log"

app=$("${COMPOSE[@]}" ps -a -q app 2>/dev/null | head -1 || true)
now= status=missing health=
[ -z "$app" ] || read -r now status health < <(docker inspect -f "$STATE" "$app") || true

to=
if [ -n "$want" ]; then
  for t in "$want" "rollback-${want:0:8}" "kept-${want:0:8}"; do
    if [ -n "$(id_of "$t")" ]; then to=$t; break; fi
  done
  [ -n "$to" ] || stop "There is no saved version called $want." "$(list)"
else
  to=$(saved | awk '$2 ~ /^rollback-/ { print $2; exit }')
  [ -n "$to" ] || stop "No earlier version is saved on this server, so there is nothing to go back to."
fi
target=$(id_of "$to")
version=$(commit_of "umi-exchange:$to")
version=${version:-$to}

if [ "$now" = "$target" ] && [ "$status" = running ] && [ "$health" != unhealthy ]; then
  stop "The site is already on $version. To go somewhere else, name it: scripts/go-back.sh <version>" "$(list)"
fi
if [ -n "$now" ]; then note "the site now: $(docker inspect -f "$ENVS" "$app" | commit)$(built "$now"). $(how "$status" "$health")"
else note "the site now: there is none."; fi
note "after this:   $version$(built "umi-exchange:$to")"

# Try the older version before anything changes: it starts beside the site, with the same keys and the same
# database, answers one question and goes away. The question is the runbook's own rule: a column the older
# code does not know is fine while it may stay empty, and a column it needs has to be there.
FIT=$(cat <<'FIT'
from django.apps import apps
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

executor = MigrationExecutor(connection)
loader = executor.loader
known = set(loader.disk_migrations)
for migration in loader.disk_migrations.values():
    known.update(tuple(old) for old in migration.replaces)
for app, name in sorted(set(loader.applied_migrations) - known):
    print(f"FIT newer {app}.{name}")
for migration, _ in executor.migration_plan(loader.graph.leaf_nodes()):
    print(f"FIT bad {migration.app_label}.{migration.name} is a database change it needs, and it was never made")
there = {}
with connection.cursor() as cursor:
    cursor.execute(
        "select c.relname, a.attname, not a.attnotnull or a.atthasdef or a.attidentity <> ''"
        " from pg_attribute a join pg_class c on c.oid = a.attrelid join pg_namespace n on n.oid = c.relnamespace"
        " where n.nspname = current_schema() and c.relkind in ('r', 'p') and a.attnum > 0 and not a.attisdropped"
    )
    for table, column, may_be_left in cursor.fetchall():
        there.setdefault(table, {})[column] = may_be_left
for model in apps.get_models(include_auto_created=True):
    if model._meta.proxy or not model._meta.managed:
        continue
    table = model._meta.db_table
    needs = {field.column for field in model._meta.local_concrete_fields}
    has = there.get(table, {})
    for column in sorted(needs - set(has)):
        print(f"FIT bad {table}.{column} is gone")
    for column in sorted(set(has) - needs):
        if not has[column]:
            print(f"FIT bad {table}.{column} has to be filled in, and this version does not know it")
print("FIT ready")
FIT
)
echo "Trying $version beside the site. This takes a few seconds."
try=$HERE/go-back.yml
trap 'rm -f "$try"' EXIT
printf 'services:\n  app:\n    image: umi-exchange:%s\n' "$to" > "$try"
# No input: given a terminal, compose waits for it, and the person's "yes" could go in there.
said=$(timeout 90 "${COMPOSE[@]}" -f "$try" run --rm --no-deps -T app python manage.py shell -c "$FIT" 2>&1 < /dev/null) || true
newer=$(sed -n 's/^FIT newer /    /p' <<< "$said")
bad=$(sed -n 's/^FIT bad /    /p' <<< "$said")
if ! grep -qx 'FIT ready' <<< "$said"; then
  [ "$anyway" = yes ] || stop "$version did not start with the keys and the database that are here, so going back to it" \
    "would not help. It said:" "$(tail -n 5 <<< "$said")" "" "Another one may start: scripts/go-back.sh <version>" \
    "$(list)" "Someone who knows why can add --anyway."
  note "$version did not start when tried. Going on anyway."
else
  ok "$version starts, with the keys and the database that are here"
  if [ -n "$newer" ]; then note "the database has had changes since that version:"; echo "$newer"; fi
  if [ -n "$bad" ]; then
    note "and they no longer fit it:"; echo "$bad"
    [ "$anyway" = yes ] || stop "Going back needs the database put back too, and that loses what people did since." \
      "Don't do it alone: docs/deploy-runbook.md, \"Rollback\". Someone who knows why can add --anyway."
  else
    ok "the database can stay as it is"
  fi
fi

echo
echo "The site is away for up to half a minute. Nothing people saved is lost."
if [[ "$(made "umi-exchange:$to")" < "$(made "$now")" ]]; then echo "What only the newer version could do is gone until it is repaired."; fi
if [ "$yes" = no ]; then
  printf '\nType yes and press Enter to do it: '
  # Not for good. This window holds the lock, so one that lost its line would keep every other one out. A
  # yes with no Enter is not an answer.
  rc=0
  read -r -t "$ANSWER" answer || rc=$?
  [ "$rc" -le 128 ] || stop "Nobody answered for five minutes. Run the same line again when you're ready."
  [ "$rc" = 0 ] && [ "$answer" = yes ] || stop "You did not type yes."
fi

echo
echo "Doing it. It goes on by itself now, even if this window closes. If it does, open it again and"
echo "run the same line: it says where the site is."
echo
from=$(($(stat -c %s "$HERE/release.log" 2>/dev/null || echo 0) + 1))
rm -f "$HERE/release.pid" "$HERE/release.exit"
echo "== putting the site on $version, $(date '+%a %b %-d, %-I:%M %p') ==" >> "$HERE/release.log"
setsid bash scripts/go-back.sh --change "$to" "$target" "$version" >> "$HERE/release.log" 2>&1 < /dev/null &
it=$!
trap 'printf "\nYou stopped watching. It goes on by itself. Run the same line again to see where the site is.\n"; exit 130' INT
tail -c "+$from" -s 0.2 -f --pid="$it" "$HERE/release.log"
rc=0
wait "$it" || rc=$?
exit "$rc"
