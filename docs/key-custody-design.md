# Key custody design — separating the keys from the box

> STATUS: DESIGN, written 2026-08-11 for ethics-gate item "Key custody is separated from
> root and is not all held by one person." Not yet implemented; the box stays unchecked
> until the design below is real and rehearsed. Written for the pilot-parish timeline
> (parish board meeting Sept 15). Companion: `docs/governance.md`.
>
> The gate's own words: done when the key-encryption key no longer sits in a plaintext file
> beside the database under the same root account, so that compromising the host alone does
> not hand over the key, and when at least two distinct roles are required to reach it.

## Today, honestly

`ENCRYPTION_KEYS`, `BLIND_INDEX_KEY`, and `SECRET_KEY` live in a plaintext `.env` on the
same droplet as the PostgreSQL data they protect, readable by the same root account, held
by one person. Whoever gets the machine gets both the lock and the key. That is exactly
what the gate item says must end before real parishioners onboard.

> ⚖️ **Updated 2026-10-08: the paragraph above was written 2026-08-12 and stopped being true on
> 2026-09-11.** Since then the droplet `.env` holds none of the three (`deploy-with-keys.sh check`),
> every deploy comes from the steward's laptop through the rig, and the armored ciphertext rides
> beside every backup (Fifth entry). **Two things are still true:** Docker keeps the keys in the
> app container's config on the droplet disk for as long as the container exists, readable by
> root (§Implementation, "Path chosen for the container residue"), so whoever roots the machine
> still gets the key while the app exists; and the identity is held by one person until the sealed
> envelope is in the safe.
>
> ⚖️ **2026-10-18: two containers hold the keys now, not one.** The worker (the django-q cluster
> that runs the scheduled jobs) gets the app's environment, so its config on the same disk carries
> the same keys. Same machine, same root, same residual, one more copy of it: closing the residual
> has to cover the worker too.
>
> ⚖️ **2026-11-02: CLOSED IN CODE for both containers, NOT YET DEPLOYED** (Sixth entry). The keys
> left `environment:` for a read-only bind mount from a root-owned `0700` tmpfs directory. **Until
> the first rig deploy on the new compose, the two paragraphs above still describe production.**
>
> ✅ **2026-11-03: DEPLOYED AND VERIFIED BY INSPECTION.** No container's `config.v2.json` carries a
> key — **0**, where it was **2** (app and worker) before the deploy. The two paragraphs above no
> longer describe production (Sixth entry).
> The price is named in the Sixth entry: a reboot now takes the app down until the rig re-runs.
>
> ✅ **2026-11-09: that price was paid for real for the first time.** The server was off for a day
> and a half over a billing failure. When it came back the app stayed stopped until the rig ran from
> the laptop, 3 minutes 23 seconds later (Eighth entry;
> `docs/incidents/2026-11-08-server-off-34-hours.md`).

## The design (v1 — smallest thing that honestly meets the words)

Three changes, in order:

1. **Keys encrypted at rest everywhere.** The live key material moves into an
   age-encrypted file (`secrets/keys.env.age`, sops-style single file). The droplet at
   rest holds only ciphertext. The repository never holds keys in any form; backups (B2)
   carry only ciphertext alongside the database dumps they already carry.

2. **Decrypt-at-deploy, from a different machine.** The age *identity* (private key) lives
   on the steward's laptop — never on the droplet. Deploys and restarts run a small wrapper
   from the laptop that decrypts the keys over SSH straight into the container environment.
   Compromising the droplet alone now yields ciphertext, not keys.

3. **Second role: the parish holds break-glass.** A sealed envelope goes into the parish
   office safe containing: a printed copy of the age identity, one page of plain-English
   instructions, and the succession note from `docs/governance.md`. Opening the envelope is
   a two-person act (pastor + one named trustee), is logged, and triggers immediate key
   rotation (`manage.py rotate_keks`) once a new steward is in place. Reaching the keys now
   requires either the steward's laptop OR two named parish people at the safe — at least
   two distinct roles, neither of which is "whoever roots the droplet."

## Named residuals (accepted, not hidden — the gate deserves honesty)

- **Process memory.** A running app must hold the KEK in memory. Full host compromise
  while the app is running can read process memory. No single-box design removes this;
  what the design removes is the at-rest plaintext and the survives-a-reboot copy.
- **Docker metadata.** ✅ **CLOSED IN CODE 2026-11-02 (Sixth entry), ~~not yet verified on the
  droplet~~ VERIFIED ON THE DROPLET 2026-11-03 — 0 containers carry a key on disk.** ~~Environment injected into a container is written by Docker into its
  container-config JSON on disk. v1 mitigates by injecting via an env-file on a tmpfs mount
  consumed at `up` time, but a residue in container metadata is possible depending on the
  compose path chosen at implementation.~~ **It was possible, it happened, and it stood for
  seven weeks.** The keys are no longer in `environment:` at all: they arrive as a file on a
  tmpfs bind mount, so the container config records the **path**. The steward chose this over
  the sidecar / managed-store fallback this bullet offered. **What a root attacker can still
  read: the tmpfs file and process memory, while the app runs. Nothing after a reboot.**
- **Availability coupling.** ~~The droplet can no longer restart the app unattended after a
  reboot; the steward's laptop (or the safe) is needed.~~ For a parish notice-board this is
  an acceptable trade: hours of downtime are annoying; a silent key theft is a betrayal.
  The uptime monitor (monitoring runbook) makes the downtime loud.
  ⚖️ **What was built, 2026-10-08 (this section was never updated after the build):** the
  reboot half was **disproved by rebooting production on 2026-09-11** (Third entry): Docker
  replays the container's stored environment, so the app restarts unattended with its keys.
  The coupling that remains is narrower: any **recreate** (a new image, a compose change) needs
  the steward's laptop. **And the reason restarts work is the Docker-metadata residual above,
  which is real:** the keys sit in the container's config on disk for the container's lifetime
  (§Implementation). That residual is open, and closing it (a secrets sidecar or a managed
  store) or accepting it in writing is the steward's call.
  ⚖️ **2026-11-10, because this bullet stopped at 10-08:** the Sixth entry (2026-11-02) closed
  that residual and brought the coupling back by design, so **a restart of the server needs the
  laptop again.** It happened for real on 2026-11-09 (Eighth entry): the app sat stopped, not
  looping, until the rig ran.
  ⚖️ **2026-12-26:** and a *recreate* has not needed the laptop since that same Sixth entry. Only a
  restart of the server does (Ninth entry).

## Tenth entry, 2026-12-27: the nightly copies are locked with the same key

**What changed.** `scripts/backup.sh` locks each copy of the database, whole, before it is written
anywhere. It uses the pair this design already had: the droplet gets the **public** half, which locks and
cannot open, and the identity opens. So the identity now opens two things, the key file and every copy
made from this night on. The dated key file kept beside each copy (`umi-<stamp>.keys.env.age`, Fifth
entry) is unchanged.

**How it is kept true, each with a test:**

- No `age`, no public half, or a file that holds the private one: no copy, an `ERROR` line, and no
  heartbeat, so the monitor speaks up. No setting asks for an open copy.
- The droplet cannot look inside a copy afterwards. So the script asks while the dump goes past: does it
  hold a key, and does it end with `pg_dump`'s own last line? A night that goes wrong keeps nothing.
- `deploy-with-keys.sh` brings the public half on every deploy, and refuses one that the identity in the
  steward's hand does not open. Copies locked to a key nobody has would look like good ones.
- **Nothing on the droplet can tell whether a copy opens.** Only the rehearsal can, on the computer that
  holds the identity (`docs/deploy/vps-runbook.md` §9.1).

**What it costs, said plainly:**

- Putting the database back needs the steward's laptop, or the envelope. Going back to an earlier version
  does not: that leaves the database alone (`docs/going-back.md`).
- If the laptop and the envelope were both lost, no copy would open again. A second key is one more line
  in `age-recipients.txt`; whether to have one, and who would hold it, is still open.
- The sheet in the envelope opens more than it did, so the page that goes with it says so now
  (`docs/envelope-instructions.md`). Who may open it, and when, has not changed.
- After a new identity is made, the copies from before still need the old one until they age out
  (`docs/runbooks/key-rotation.md`).

**What the lock does not do.** It keeps a copy from being read. It does not say who made it, because
anybody who has the public half can lock a file to it. So the rehearsal treats what it opens as data: the
scratch database runs in a container of its own, in memory, and `psql` is told to obey nothing in the copy.

## Ninth entry, 2026-12-26: a release no longer hangs on the line, and the last version can come back without the laptop

**Two things this record had not followed through.** The Sixth entry made the keys a file in the
droplet's memory. From then on a container created *on the droplet* has them too, for as long as the
droplet has not restarted, and four runbooks went on saying it does not. And the release still ran
inside the ssh session from the laptop, with a trap that shredded the keys if it ended early.

Both were measured on a scratch server: the droplet's Ubuntu, Docker 29.8.0 and Compose v5.5.1, `/run`
in memory, real ssh, throwaway keys, one encrypted person in its database.

| Tried | The rig as it was | Now |
|---|---|---|
| The terminal closes in the seconds the app is being replaced | Both containers left at `Created`, the keys shredded, no page. `docker start` on the server found no keys. Only the laptop could repair it | The release goes on by itself. 12 seconds later the site was up, the keys in place, the encrypted name readable |
| The release fails while the site is still fine (making the worker failed) | The keys shredded all the same. The running app looked well and its next restart ended at `Exited (127)` | The file it found is back in its place, and it says so. The restart is healthy |
| The version from before is started on the server, with nothing from the laptop | Written down as impossible | Starts in 3 seconds, with the same key file and database, and reads the encrypted name |
| The server restarts, then someone tries to go back | | Refused before anything is touched. The rig from the laptop brings the site back, as in the Eighth entry |

**What changed in custody.** During a release the previous key file keeps a second name beside the live
one, `keys.env.before`, in the same root-only folder in memory, and it is removed when the new version is
up. The release writes a log there, which holds no key (tested). A release that is killed outright cannot
shred its merged copy, so that stays in the same folder until the next release or a restart: no wider than
the live file it sits beside. `scripts/go-back.sh` never reads the key file. It only asks whether it is a
file, because after a restart Docker leaves a folder there.

**What this does not show.** Nobody has gone back on the real droplet yet, or opened its console from a
phone. `docs/going-back.md` is the page for that day.

## Eighth entry, 2026-11-09: the first real restart, and what the Sixth entry got wrong about it

**Nothing was changed for this entry. It records what the design did the first time the thing it
was built around actually happened.** The server was powered off for 34 hours 46 minutes over a
billing failure, and came back on its own once the bill was paid (the steward's report). Full
record: `docs/incidents/2026-11-08-server-off-34-hours.md`.

| What the design said | What happened |
|---|---|
| A restart clears `/run`, so the containers come back with no keys (Sixth entry) | ✅ They did. `/run/umi-keys` held nothing but a directory Docker had made at `keys.env` |
| "the failure is a crash loop, not silence" (Sixth entry) | ❌ **It is not a loop.** One start attempt each for the app and the worker, both refused at the mount, both left at `Exited (127)`, and no second attempt in the 2 minutes 54 seconds before the rig ran. Docker applies a restart policy only to a container that has started successfully |
| Docker leaves a directory at the missing bind source, and the rig clears it (Seventh entry: measured on a laptop, never seen here) | ✅ Seen on the droplet, Docker 29.8.0. The rig cleared it and swapped the key file in |
| "Recovery is re-running the rig from the steward's laptop" (Sixth entry) | ✅ 24 seconds, exit 0, no migrations pending. The app started 3 minutes 23 seconds after the server booted |

**Checked after, read off the box:** the key file equals the laptop's decrypt by hash, mode `600`,
owned by the image's runtime uid, in a `700` root directory; no key name among the 40 environment
names of the app or of the worker, with `UMI_SECRETS_FILE` present as the control; `.env` holds no
key line; site, `/health/` and login `200`, with a `404` control.

**What "quiet" changes.** `docker ps` shows `Exited`, not `Restarting`, and nothing on the server
will ever bring the app back. The uptime monitor is the only thing that makes this failure loud.
The Sixth entry's sentence is corrected in place below, and so is the comment in
`scripts/deploy-with-keys.sh` that repeated it.

**What 3 minutes 23 seconds does not show.** It was that short because someone was at the laptop
when the server came back. The honest size of the coupling is "as long as nobody is at the laptop",
and the sealed envelope is what bounds that when the steward cannot be.

## Seventh entry, 2026-11-03: reading the rig before a rotation found it could not safely run one

**His key "32": rotate the keys before real data lands.** Nothing was deployed for this entry. A
read-only look before touching production found five defects. Four come from the Sixth entry's
move of the keys into a mounted file, and none had a failing test, because the stubs only ever
saw a first deploy.

| Found | What it would have done | Fix |
|---|---|---|
| Compose cannot see a keys-only change. `compose --dry-run` on the droplet read `Container docker-app-1 Running` | A rotation reports success while the app keeps its old keys in memory and the old inode in its mount, and `rotate_keks` through `docker exec` sees the old keys too | `--force-recreate` on the app and the worker. The same dry run shows the database and Redis are not recreated |
| After a reboot Docker creates a **directory** at the missing bind source, and `rm -f` cannot remove one (measured on a local daemon, 29.1.3; the droplet runs 29.8.0 and has not been rebooted to see it). ⚖️ *Seen on the droplet 2026-11-09, and the fix held: Eighth entry* | The rig aborts under `set -e`, so the one documented way back from a server reboot does not work | The directory is cleared right before the swap |
| The rig removed the live key file first, and its trap shredded whatever was there | A run refused over a dirty `.env` leaves running containers whose next restart fails | Keys are staged at `keys.env.new`. The live file is touched only at an atomic `mv`, after every check has passed |
| Nothing checks what arrived. A failed decrypt on the laptop reaches the droplet as an empty stream, and `cat` succeeds on it | With `--force-recreate`, a bad decrypt replaces a healthy app with one that cannot boot | Refused unless all three names carry a value. The message names keys, never values |
| `encrypt` wrote over the ciphertext in place (`age` 1.2.0's `-o` overwrites, measured) and proved nothing about the result | A power cut mid-write leaves zero bytes where the only working copy was; a wrong recipients file swaps it for a file nobody can open | Temp file, `sync`, round-trip proof against the plaintext, the previous copy archived, then rename |

**A census that lied, kept because it nearly mattered.** Counting Fernet tokens in `pg_dump` first
read `0` from an **empty dump** (`dump lines: 0`), because sourcing `.env` had failed. Redone, a
loose `gAAAAA` search read `5`, which looked like data `rotate_keks` does not cover. It was not: all
five are `django_q_task.result`, pickled (header `80 05 95`), 57 bytes decoded, and a Fernet token
is at least 73. A strict search reads `0` across all 5161 lines. **Print the size of what a count
was taken over, or a zero means nothing.**

What a rotation costs, and the procedure, are in `docs/runbooks/key-rotation.md`.

✅ **RUN ON PRODUCTION 2026-11-03, the same night, on the steward's key "32", by the agent.** A
backup first (`umi-20261104-010957`, off-site, its key file beside it). Then all three keys were
replaced: `<new>,<old>` went in at 20:11 EST, `rotate_keks` re-wrapped 0 keys because no envelope
row exists yet, the three censuses read clean, and `<new>` alone went in at 20:14 EST.

Read off the box afterwards: the key-file hash in the app, in the worker and on the host equals the
staged file; one key loaded; an envelope round trip works; site, `/health/`, login and static `200`;
none of the 5 container configs carries a rotated key, by exact name or by value, with a positive
control that found 2; `bright_line` HOLDING. Nobody was signed out, because 0 accounts had signed in
within 24 hours, and 0 jobs were queued.

**Each deploy took the app down for about 20 seconds, stop to healthy (Docker's events), not the
"few seconds" the runbook promised.** Corrected there. The pre-rotation ciphertexts stay archived on
the laptop until 2026-12-04, when the last backup taken under the old keys ages out.

## Sixth entry, 2026-11-02: the container residue is CLOSED IN CODE — and it cost the reboot back

**His key "2a", chosen over a secrets sidecar and over accepting the residue in writing.**

**What was wrong.** Every key named in `docker/docker-compose.prod.yml`'s `environment:` block was
written by Docker into `/var/lib/docker/containers/<id>/config.v2.json` **on disk**, and kept there
for the container's lifetime. So from 2026-09-11 — the day the rig fixed the boot failure by naming
the keys there — **rooting the host still handed over the key**, which is exactly what this box
exists to end. 2026-10-18 doubled it: the worker took the same block.

**What changed, three parts:**

| part | change |
|---|---|
| `config/settings/base.py` | reads `UMI_SECRETS_FILE` and lets it win over the environment, so a stale `.env` key cannot win a rotation. **Only the four key names are honoured** (allowlist; five since 2026-12-06, when `FEDERATION_PRIVATE_KEY` joined them so the federation key travels with the others). Refused outright: set-but-missing, a **symlink**, anything not a regular file, a file **readable beyond its owner**, and a file carrying **no** key — the dangerous state is always the one that looks configured |
| `docker/docker-compose.prod.yml` | **no key material in `environment:` at all**; app **and** worker carry `UMI_SECRETS_FILE=/run/umi/keys.env` and bind-mount `/run/umi-keys/keys.env` **read-only** |
| `scripts/deploy-with-keys.sh` | writes into **`/run/umi-keys`, made root-owned `0700` before any plaintext lands**; removes any existing file before writing; the key file **survives** a successful deploy; chowned to the image's runtime uid, **discovered from the image** |

🔴 **Corrected the same night, on an automated security review of the first commit, and both
findings were real.** The first version wrote to **`/dev/shm`** and read with
`read_env(overwrite=True)`:
- **`/dev/shm` is mode `1777`.** Any local user could pre-create the key path — or plant a
  symlink at it — and root's `cat >` would write the keys into a file **they** owned, or wherever
  the link pointed. *That weakened the exact property this entry exists to strengthen.* `/run` is
  root-owned `0755`, so a non-root user cannot create anything there at all.
- **`read_env` honours any name.** A writable key file was therefore **config injection**
  (`DATABASE_URL`, `DJANGO_SETTINGS_MODULE`), not merely key disclosure. The allowlist bounds the
  blast radius to exactly the keys.
- **The uid-collision finding mostly dissolves under the first fix.** `useradd -r` allocates a low
  *system* uid and the host's own system accounts live in that same range, so a collision is
  likely rather than theoretical — **but no host user can traverse a root-owned `0700` directory
  to reach the file, whoever owns it.**
- 📌 **The lesson is the 2026-09-11 one again, in a new place: a path being tmpfs says where the
  bytes live, not who can reach them.** RAM-only was the property I was checking; the directory
  mode was the one that mattered.

**Why the uid is discovered and not pinned:** the image runs as `USER umi`, so a root-owned `0600`
file is unreadable inside the container and the app would boot with no keys. Pinning a uid in the
Dockerfile would orphan the named volumes that user already owns (`app_logs`, `geo_data`,
`staticfiles`) — **that is an outage, not a hardening.** No `chmod 400`: the `:ro` on the mount is
what makes the file read-only to the container, and clearing the owner's write bit only breaks the
shred on the failure path.

🔴 **THE COST, stated at full size because it is a real regression: the availability coupling the
Third entry disproved is BACK, by design.** `/run` is tmpfs and is cleared by a reboot, so after one the
containers come back with **no keys** and production fails fast. The droplet takes unattended 02:00
security-upgrade reboots, and the Third entry called those safe *precisely because* of the residue
this entry removes. **Recovery is re-running the rig from the steward's laptop.**
- **Why that is still the right trade, in the design's own words:** *"hours of downtime are
  annoying; a silent key theft is a betrayal."*
- **What makes it survivable:** the failure is ~~a **crash loop, not silence**~~ **loud to the
  uptime monitor and silent on the server** — and
  `scripts/monitor_liveness.sh`, built the same night, is what proves the alert about it can still
  reach a human (`docs/monitoring-runbook.md` §Watching the watcher).
  ⚖️ *Corrected 2026-11-10 from the first real restart (Eighth entry): there is no loop. Docker
  tries each container once, leaves it at `Exited (127)`, and does not try again.*

⚖️ **Honest scope — what this does NOT claim.** The keys are now in **RAM at a known
root-readable path** for the container's lifetime, plus process memory. That is **strictly better
than on disk** (tmpfs is never written to a block device and a reboot clears it) and it is **not
unreachable**. A full host compromise while the app runs still reads them. No single-box design
removes that; §Named residuals said so from the start and still does.

⚠️ **NOT YET DEPLOYED, and nothing here is verified on the droplet.** This is tests-green on a
branch: `tests/test_secrets_file.py` (10) pins the settings path, both services' mounts, and the
rig's half; `tests/test_deploy_with_keys.py` was **rewritten, not deleted**, where it pinned the old
contract — the 2026-09-11 and 2026-10-01 outage lessons are kept in those tests' docstrings because
the thing they protect (*the keys must actually REACH the container*) is unchanged; only the
mechanism moved. **The first deploy is the rehearsal, and it is the steward's hand.**

✅ **DEPLOYED AND VERIFIED 2026-11-03**, run by the agent on the steward's keys, every step approved
as it ran (record: `umi-brain/projects/deploy-handlist-2026-11-03.md`). Read off the box, not
attested:
- **0** containers carry a key in `/var/lib/docker/containers/*/config.v2.json` — **2** before
  (app and worker). This is the inspection the Done-when line below asks for.
- `/run/umi-keys` is `700 root`; the key file is `600`, owned by uid 999, the image's runtime user;
  the app and the worker both read it as that user; nothing is left in `/dev/shm`.
- A `docker restart` of the app came back `healthy` in ~12 s by re-reading the mounted file. That is
  the path the old design only survived **because of** the residue now gone.
- From outside: site `200`, `/health/` reports `status`, `db` and `cache` ok.

**Two failures on the way, both caught before anything on the box changed:** the first rig run
stopped at the image lookup (Compose v5.5.1 ignores the service name in `config --images app` and
prints every image; fixed in #233, whose test stubs now answer the way the real tools were measured
to), and a laptop power cut one minute after #233 merged left the rig at **0 bytes** on disk, which
was found and repaired before the rig ran again. The paragraph above is kept as the record of what
was true until then.

## Fifth entry, 2026-10-01: rotation rehearsed on a scratch box, and the envelope's missing half

**Stage 1 of the rotation rehearsal is done** (the "scratch box" of `## Implementation`, below). It
ran on the steward's laptop with a throwaway age identity, throwaway keys and scratch Postgres
databases. The real `~/.config/umi/keys.env.age` was checksummed before and after: unchanged. It
followed the rotation line exactly, through the real `deploy-with-keys.sh encrypt`:

| Step | Result |
|---|---|
| Encrypt the staging file, decrypt it again | byte-identical |
| Seed one row per envelope family under key A (a person's name and contact, a case summary, a case note, an on-behalf name) | all readable |
| `ENCRYPTION_KEYS=B,A`, then `rotate_keks --dry-run`, then `rotate_keks` | 5 wraps pending, then `Total: 5` |
| Retire A (`ENCRYPTION_KEYS=B`) | all readable |
| Restore a dump taken BEFORE the rotation, read with B alone | all unreadable (`ValueError`) |
| The same dump, read with the archived A | all readable |

**The rule the last two rows earned: archive the old key, never destroy it, until the last backup
taken before the rotation has aged out** (30 days: `scripts/backup.sh` and the B2 lifecycle rule).
A backup is a dump, and its records stay wrapped under the key that was current when it was taken.
Retiring the old key from the live list is safe. Destroying it silently crypto-shreds every older
backup.

**Stage 2, the real droplet, was attempted the same evening and stopped by a real gap** (the
founder's key "3", run one command at a time with his approval):

- The pre-rotation backup went off-site with its key file beside it (the next section's fix,
  proven in production on its first run).
- The key file was staged as `ENCRYPTION_KEYS=<new>,<old>`, round-tripped byte-identical and
  deployed. **The app booted with no key at all**: `docker/docker-compose.prod.yml` passed only
  `ENCRYPTION_KEY` into the container, never the list (`The "ENCRYPTION_KEY" variable is not set`).
  Production refused to start and **the site served 502 for about four minutes (~21:48–21:52 UTC).**
- **Rolled back** by putting the pre-rotation key file back and redeploying: `/health/` 200. No
  record had been re-wrapped (`rotate_keks` never ran), so nothing needed the new key, and it was
  shredded unused.
- **Why the scratch box missed it:** the rehearsal ran Django directly with the keys in its
  environment, not through compose. A rehearsal that skips the real launcher cannot catch a
  launcher gap; this is the same defect class as the Second correction (09-11).
- **Fixed:** compose now passes `ENCRYPTION_KEYS=${ENCRYPTION_KEYS:-}` (empty keeps a single-key
  setup working), pinned by `test_compose_passes_the_key_list_so_rotation_can_reach_production`.
  Stage 2 re-runs after this merges and the droplet pulls it (compose is read from the droplet's
  checkout; the image does not change).

**Stage 2 re-ran the same night and is DONE** (22:28–22:32 UTC, every command on his approval,
with an automatic rollback armed on each deploy):

| Step | Result |
|---|---|
| Preflight, laptop, throwaway keys: production settings with an empty `ENCRYPTION_KEY` and a two-key list | boots, 2 keys loaded, envelope round-trip ok |
| Droplet pulls `ca1efe0d` (the compose fix); fresh backup | `umi-20261001-222813`, off-site, its key file beside it |
| Deploy `ENCRYPTION_KEYS=<new>,<old>` | `/health/` 200; the container loaded **2** keys |
| `rotate_keks --dry-run`, then `rotate_keks` | **0 wraps**: production holds no envelope rows (`bright_line`: 0 sensitive) |
| Census before retiring the old key (`migrate_on_behalf_envelope --verify`) | legacy 0, unreadable 0 |
| Deploy `<new>` alone | `/health/` 200; the container loaded **1** key |
| Verify | `/dev/shm` 0 · `.env` key lines 0 · pages 200 · backup `umi-20261001-223156` carries the new, armored key file |

**Honest scope:** production had nothing to re-wrap, so tonight proved the whole path (staging,
compose, deploy, rotate, retire) but not the re-wrap of real rows; that is proven on the scratch box
(5 of 5). The old key is kept: the laptop archives `keys.env.age.pre-rotation-20261001-*` until
2026-10-31, for backups taken before tonight, which carry no key file of their own.

### The envelope needs the key FILE, not only the identity

The identity unlocks `keys.env.age`; it is not the keys. That file exists only on the steward's
laptop (Third entry: "The keys exist only in container memory and in `keys.env.age` on the
laptop"), and `scripts/backup.sh` does not copy it (no reference to it in the script), although
§The design item 1 says backups carry the ciphertext. **So an envelope holding only the printed
identity recovers nothing if the laptop is lost.**

The fix is the steward's call. Recommended: the envelope carries the key file too, on a USB drive
and printed as text (`age -a`), replaced after every rotation; and `backup.sh` uploads the ciphertext
beside each dump, so a second copy exists off the laptop. `docs/envelope-instructions.md` is written
for the first option.

**Chosen the same day, both halves (his key "6"), and the code half is BUILT:**
- `deploy-with-keys.sh encrypt` writes **armored** age, plain ASCII that can be printed. The file
  made before this change is binary; it becomes printable at its next `encrypt`.
- Every `deploy` ends by copying the **ciphertext** (never plaintext) to the droplet at
  `/var/backups/umi/keys.env.age`, mode 600, written beside the target and renamed. The path is
  outside the checkout on purpose: the image is built with `COPY . .`. `copy-ciphertext` does the
  copy alone.
- `backup.sh` keeps a dated copy beside every dump (`umi-<stamp>.keys.env.age`) and uploads it
  next to the dump, verified the same way. It ages out with the dump, so **every backup carries
  the key file it needs for exactly as long as the backup lives**, which is the archive rule above,
  done by the nightly job instead of by memory. It refuses any file that does not start like age
  ciphertext (binary or armored), so a plaintext keys file left there by mistake is never copied
  or uploaded.
- The envelope half is the steward's hand: the printed key file and a USB copy beside the identity.
- Pinned by `tests/test_deploy_with_keys.py` and `tests/test_backup_script.py` (§"The key file
  travels with the dump").

**After any break-glass opening, replace the identity too, not only the keys.** `rotate_keks` moves
records to a new key, but a new key file encrypted to the old recipient is readable by anyone who
saw the old identity.

## Fourth entry, 2026-09-28: the rig now migrates

The rig stopped at `up -d app`, and nothing else in the stack migrates: the image runs gunicorn and
nothing more. #174 carried `accounts.0006`, so migrate had to be run by hand straight after the rig,
or the new code would have queried a column the old schema did not have.

`deploy` now finishes the job. After `up -d app` it notes the new container's id, shreds tmpfs
exactly as before, then runs `docker exec <id> python manage.py migrate --noinput`. The migrate step
comes after the shred on purpose: the container already holds its keys (Third entry, below), so it
never needs the plaintext file, and tmpfs lives no longer than it did. A failed migrate stops the rig
with `MIGRATE FAILED` and says what state it left behind. Pinned by
`tests/test_deploy_with_keys.py::test_deploy_migrates_after_up_and_after_the_shred`.

Unchanged, and still the steward's job: take the backup before building (`docs/deploy/vps-runbook.md`
§10). The rig migrates; it does not check that a backup exists.

Same day, a second fix. The shred was an ordinary line after `up`, and the remote script runs under
`set -e`, so a failed `up -d app` exited before it and left the decrypted keys in `/dev/shm` until the
droplet next rebooted. A trap on EXIT, set before any plaintext lands, now shreds both files on every
path. Pinned by `test_a_failed_up_still_shreds_the_keys`, which runs the real remote script against a
fake droplet whose `docker ... up` fails.

## ✅ Third entry, 2026-09-11 (same night, after the fixes) — **THE RIG NOW WORKS, AND THE AVAILABILITY RESIDUAL IS DISPROVED**

Both defects below are fixed, and the rehearsal was re-run end to end against production.

**Proven, in this order, on the live droplet:**

1. Age identity generated on the steward's laptop, mode `600`, recipients file verified to match.
2. Key material encrypted; **round-trip decrypt compared byte-for-byte against the original**.
3. Key lines removed from the droplet `.env` (backup taken first).
4. `deploy` run from the laptop → keys decrypt locally, travel an ssh pipe into `/dev/shm`, merge
   with the key-free `.env`, container **force-recreated**, tmpfs shredded.
5. Site returned **200 on apex and `www`**, `/health/` reporting `db: ok, cache: ok`.
6. `check` clean · `.env` key lines **0** · `/dev/shm` **empty** · and the running container holds
   all three keys (87 / 45 / 45 bytes). **The keys exist only in container memory and in
   `keys.env.age` on the laptop.**

### ⭐ The availability residual is FALSE — corrected, not softened

§Named residuals says: *"The droplet can no longer restart the app unattended after a reboot; the
steward's laptop (or the safe) is needed."*

**Tested by rebooting production.** `uptime` returned `0 minutes`, all four containers came back
**unattended**, the app was healthy in ~30 seconds with **all three keys present**, and `.env` still
held none. Apex and `www` both 200.

**Why the design was wrong:** Docker stores a container's environment in its config and replays it
on restart. `restart: unless-stopped` therefore brings the app back with its keys intact from a disk
that holds none. Nobody had tested it.

📌 **The real limit, which is narrower and much better: keys survive RESTARTS, not RECREATES.** Any
`up -d` that rebuilds the container — a new image, a compose change, `--force-recreate` — needs the
steward's laptop. **That is a deploy-time dependency, not an uptime one.** The unattended 02:00
security-upgrade reboot is safe.

### Box 3 after tonight

- [x] No plaintext key material at rest on the droplet — `check` clean, `.env` = 0
- [x] **Deploy-from-laptop rehearsed on the real droplet**
- [x] Survives an unattended reboot — residual disproved by test
- [ ] **Sealed envelope in the parish safe; two named people know it exists** — needs the conversation
- [x] Rotation rehearsed once end-to-end: 2026-10-01 on production (Fifth entry; 0 rows to re-wrap
  there, 5 of 5 on the scratch box)

⚖️ **Corrected 2026-10-08: the first tick above holds for `.env`, not for the droplet.** `check`
reads `.env` only. The reboot result in this same entry is the counter-evidence: the keys came back
after a reboot because Docker had written them into the container's config on disk
(`/var/lib/docker/containers/<id>/config.v2.json`), the residue §Implementation already names. So
step 6's "the keys exist only in container memory and in `keys.env.age` on the laptop" was
overstated by one place, and the Done-when line it was meant to close stays open below.

🔴 **Until the envelope exists, the age identity is the ONLY copy of the keys, on one laptop.** That
costs nothing today — every table requiring them is empty — and it stops being true the moment real
casework lands. **No real parishioner data goes behind this key before the envelope is in the safe.**

---

## 🔴🔴 Second correction, 2026-09-11 (later the same night) — the rig does not merely sit unarmed, **IT HAS NEVER WORKED**

> ✅ **Both defects below are now FIXED** — see the entry above. This section is kept as the record
> of what was found and how, because the *reason* no test caught them is the durable lesson.

The correction below said the rig was built and never switched on. **Attempting to switch it on,
against the rebuilt production droplet, found two independent defects — either one fatal.** The
rehearsal did exactly the job a rehearsal exists for.

### Defect 1 — the decrypted keys are thrown away

`scripts/deploy-with-keys.sh`, the final line of `cmd_deploy`:

```bash
age -d -i "$IDENTITY" "$KEYS_AGE" | ssh "$DROPLET" "bash -s" <<< "$remote_script"
```

**The pipe and the here-string both claim ssh's stdin, and the here-string wins.** So `bash -s`
reads the *script* from stdin; the script's own first line, `cat > /dev/shm/umi-keys.env`, then
reads from that same, already-exhausted stream. **The plaintext from `age` is discarded entirely.**

Observed: the deploy failed with the script's own catch-all, `deploy failed — plaintext was confined
to the pipe and tmpfs`, which is true and says nothing about why.

**A working form** — pass the script as an argument so stdin stays free for the data:

```bash
age -d -i "$IDENTITY" "$KEYS_AGE" | ssh "$DROPLET" "bash -c $(printf '%q' "$remote_script")"
```

Proved in place: with this form the keys arrive, the merge happens, and the container recreates.

### Defect 2 — `--env-file` does not put anything in the container

This one survives fixing defect 1, and it is the design-level error.

```bash
docker compose --env-file /dev/shm/umi-full.env -f docker/docker-compose.prod.yml up -d app
```

**`--env-file` supplies variables for compose's own `${VAR}` substitution in the YAML. It does not
inject them into the container.** The app service takes its environment from `env_file: ../.env`,
and `docker/docker-compose.prod.yml` names only `DJANGO_SETTINGS_MODULE`, `DATABASE_URL` and
`REDIS_URL` in its `environment:` block — **`SECRET_KEY`, `ENCRYPTION_KEY` and `BLIND_INDEX_KEY` are
not there.**

So once the key lines are removed from `.env` — which the rig requires, and checks for — the app has
no keys at all. Observed, with the site 502 for about three minutes:

```
django.core.exceptions.ImproperlyConfigured: SECRET_KEY must be set to a unique
secret value in production; the insecure development default is not allowed.
```

Recovered from a `.env` backup taken before the migration. **Take that backup; it is the difference
between a three-minute outage and a night of one.**

**The fix this needs (NOT applied — it is a code change and wants tests):** add the three key names
to the app service's `environment:` block as `${SECRET_KEY}` etc., so the `--env-file` merge
actually reaches the container. Then re-run the rehearsal.

### Why no test caught either

`tests/test_deploy_with_keys.py` has eight tests. They cover `encrypt` round-trip, the refusals
(missing identity, missing ciphertext, missing recipients), `check` in both directions — and
`test_deploy_dry_run_plan_keeps_plaintext_in_tmpfs_and_shreds`, which asserts on **the text of the
dry-run plan.** ⚠️ **Nothing in the suite ever executes a deploy.** The plan string was correct;
the code that runs it was not, and the code that runs it is the whole rig.

📌 **The sharpened lesson, and it is narrower than "built ≠ armed": A DRY RUN THAT PRINTS THE RIGHT
PLAN IS EVIDENCE ABOUT THE PLAN, NOT ABOUT THE EXECUTION.** Both defects live in the two lines the
dry run deliberately skips.

### What the rehearsal DID close

- ✅ Age identity generated on the steward's laptop, mode `600`, recipients file verified to match.
- ✅ Key material encrypted to `~/.config/umi/keys.env.age`, **round-trip proven byte-for-byte**.
- ✅ `deploy-with-keys.sh check` confirmed clean against a droplet `.env` with the key lines removed.
- ❌ **Deploy-from-laptop is still owed.** It was attempted, and it failed.

⚠️ Also found: `UMI_DROPLET` still defaults to `root@143.244.167.7` — **a destroyed droplet whose IP
has returned to DigitalOcean's pool.** Every invocation must set it explicitly until that is fixed.

---

## 🔴 Status correction 2026-09-11 — BUILT, but never ARMED

Found while recovering from `docs/incidents/2026-09-05-droplet-destroyed.md`. On the steward's
laptop, **`~/.config/umi/` does not exist** — no `age-identity.txt`, no `age-recipients.txt`, and
no `keys.env.age` ciphertext anywhere on the machine. `age` and `age-keygen` are installed;
`scripts/deploy-with-keys.sh` has exactly one commit, the #147 build, and was never run.

**So the production droplet ran the pre-custody way — plaintext keys in `.env` — from #147 until it
was destroyed.** Every protection described above was designed, merged, tested in isolation, and
never switched on. The unticked checklist line *"Deploy-from-laptop rehearsed on the real droplet"*
was the only honest signal, and it was easy to read as a formality rather than as **the rig is off**.

📌 **Lesson, and it generalises past this rig: a merged implementation is not a live control.**
Between BUILT and ARMED there is a step that only a person can take, and nothing in this repo could
tell the difference. Where a control matters, its *armed* state needs a check that fails loudly —
not a checkbox in a design doc.

**No data was lost to this.** Every table requiring `ENCRYPTION_KEYS` was empty; see the incident.

⭐ **The rebuild is the owed rehearsal, and it is the cheapest one that will ever be available** —
a fresh host with nothing on it to lose. Generate the identity, encrypt the keys, deploy from the
laptop, and tick the rehearsal line for real.

## Implementation (BUILT 2026-08-12, keyed; ~~rehearsal still owed~~ rehearsed and armed on production 2026-09-11, Third entry)

- **`scripts/deploy-with-keys.sh` exists** (tests: `tests/test_deploy_with_keys.py`,
  skipped where `age` is absent). Three modes:
  - `encrypt <plaintext-env-file>` → age-encrypts to `$UMI_KEYS_AGE`
    (default `~/.config/umi/keys.env.age` — **outside the repo**; `secrets/` is
    gitignored as a brief staging spot). Refuses without a recipients file; tells the
    steward to shred the plaintext.
  - `deploy` → age-decrypts on the laptop and pipes STRAIGHT over ssh into droplet
    tmpfs (`/dev/shm`, `umask 077`, no scp, no laptop temp file), refuses if the droplet
    `.env` still carries plaintext key lines, merges tmpfs keys + key-free `.env` into
    `/dev/shm/umi-full.env`, runs the runbook's exact compose invocation from it, then
    shreds both tmpfs files. `DRY_RUN=1` prints the full remote plan without connecting.
    ⚖️ **Superseded 2026-11-02 (Sixth entry):** tmpfs is now **`/run/umi-keys`**, made
    root-owned `0700` first (never the world-writable `/dev/shm`), and only the merge file
    is shredded; the key file stays, bind-mounted read-only into app and worker.
  - `check` → proves the droplet `.env` (or `--local-file <f>`) holds no
    `ENCRYPTION_KEYS` / `BLIND_INDEX_KEY` / `SECRET_KEY` lines.
- **Path chosen for the container residue (the design's named question):** env-file merge
  in tmpfs, consumed at `up`. What a root attacker can still read: Docker writes the
  container's resolved environment into its container-config JSON
  (`/var/lib/docker/containers/<id>/config.v2.json`) for the LIFETIME OF THE CONTAINER —
  that residue is real and stays. It disappears only on container removal; it is not an
  at-rest survives-redeploy plaintext file, but a rooted host while the app exists can
  read the keys there (as it could read process memory). Closing it fully = a secrets
  sidecar / managed store — still deferred, still the steward's call, per the residuals
  section above.
- **Migration steps on the droplet (steward's hand, at the rehearsal):** compose the key
  lines into a scratch file → `encrypt` it → remove those lines from `/opt/umi-exchange/.env`
  → `deploy` → `check`. Rotation unchanged: new KEK prepended to `ENCRYPTION_KEYS` in the
  plaintext staging file, re-`encrypt`, `deploy`, `manage.py rotate_keks`, retire old.
- **Still owed before the gate box ticks (unchanged):** ~~the rehearsal (scratch box, then
  droplet at a quiet hour, screenshots + date recorded here) and~~ the sealed envelope in
  the parish safe (printed identity + plain-English instructions), recorded in
  `docs/governance.md`. *(The rehearsal ran on production 2026-09-11, Third entry; updated
  2026-10-08.)*

## Done-when checklist (tick the gate box only when ALL are true)

- [x] No plaintext key material at rest on the droplet (verified by inspection).
  *2026-11-10: ⚖️ **CORRECTION: this tick was wrong when it was made, and it is true now.** The
  2026-11-03 inspection below opened Docker's `config.v2.json` and `.env`. It never opened `/root`,
  where `.env.pre-custody.bak` and `.env.pre-custody2.bak` still held the then-live `SECRET_KEY` and
  `BLIND_INDEX_KEY` in plaintext. The rotation run later that same night replaced both values, and
  that is what made the line true. The two files, and two more stale copies of `.env` beside the
  live one, were shredded on 2026-11-09; a sweep of the whole disk then found the live `.env` (no
  key lines), `.env.example`, and two empty mount stubs. 📌 **An inspection covers what it opened,
  not what its sentence claims.***
  *2026-11-03: ✅ **TICKED, verified by inspection on the droplet** — `config.v2.json` carries a key
  in **0** containers (2 before), and the only plaintext is `/run/umi-keys/keys.env` on tmpfs, in a
  root-owned `0700` directory (Sixth entry). **This ticks the LINE, not box 3:** the sealed envelope
  below is still open.*
  *2026-10-08: half done. `.env` is clean since 2026-09-11 (Third entry). The container-config
  residue (§Implementation) still holds the keys on disk for the container's lifetime; this line
  ticks when that is closed or the steward accepts it in writing.*
  *2026-11-02: **closed in code** (Sixth entry) and **deliberately still unticked** — the words
  here are "verified by inspection" and nothing has been deployed or inspected. It ticks after the
  first rig deploy on the new compose, confirming `config.v2.json` carries no key and
  `/run/umi-keys/keys.env` (root-owned `0700` dir) is the only plaintext. 📌 The 2026-09-11 lesson applies to this very
  line: **a merged implementation is not a live control.***
- [x] Deploy-from-laptop rehearsed on the real droplet. (2026-09-11, Third entry; ticked here
  2026-10-08, where it had stayed open after the entry ticked it.)
- [ ] Sealed envelope in the parish safe; two named people know it exists and what it is.
- [x] Rotation rehearsed once end-to-end after the change. (2026-10-01, Fifth entry.)
- [x] Residuals section above updated to describe what was actually built. (2026-10-08.)
