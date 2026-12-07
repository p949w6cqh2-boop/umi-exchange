# Federation Dark-Launch Runbook — two real instances, quietly

> **STATUS: BUILT process, REHEARSED 2026-07-06.** The full lifecycle below (handshake → share →
> discovery → proposal → accept → §8.2 contact exchange → fulfilled → retention grace) was executed
> between two real instances over real signed HTTP on 2026-07-06, with every expected `fed.*` audit
> action verified on both sides. This runbook turns that rehearsal into the production procedure.
>
> **A "dark launch" means:** `FEDERATION_ENABLED=1` on exactly two production instances, one
> human-approved link between them, one or two consenting records shared — no announcement, no
> member comms, coordinators watching the audit log. Per `federation-design.md` §12, the manual's
> **Federation conformance level** is claimed only after Stages A–C run green in production between
> ≥2 real instances with default-OFF verified everywhere else.
>
> **2026-12-06, a DRAFT on a branch; nothing is switched on.** §P adds the production instance.
> The federation key has no safe way into production yet (§P0), so §P3 waits on a code change.

## 0. Do-not-start gates

- [ ] Threat-model must-fix **#1** confirmed on BOTH instances: the app's Postgres role is NOT
      owner/superuser of `audit_auditlog` (else append-only is bypassable). `docs/threat-model.md`.
      Check the role the running app uses, not the compose default: the app container's
      `AUDIT_DB_APP_ROLE` (`docker inspect`) must name a role that neither owns the table nor is
      a superuser. The fix is `docs/deployment-checklist.md`, "Database roles".
- [ ] Threat-model must-fix **#4** decision recorded (DV/high-risk casework default `restricted`) —
      casework never federates, but the pilot posture should be settled before widening surface.
- [ ] Both instances healthy on the ops baseline: **UptimeRobot monitor green** on `/health/`
      (`docs/monitoring-decision.md` Option C), `backup.sh` current,
      `manage.py check --deploy` = 0 issues.

## 1. Per-instance prerequisites

| Requirement | Why |
|---|---|
| HTTPS behind Caddy with the exact public hostname | signatures bind `htu` = `SITE_URL` + path; a hostname mismatch 400s every request |
| **Redis (`REDIS_URL`) — required, not optional** | `jti` replay cache must be shared across workers (prod fail-fasts on LocMemCache); sessions also ride it |
| Postgres 16, `ENCRYPTION_KEY(S)` set | shadows/outbox/contact payloads are envelope-encrypted |
| NTP (chrony) running | signed requests carry `iat` ±300 s; skew = `fed.sig_rejected: bad_iat` |
| `django-q2` qcluster running | discovery poll (15 min), outbox delivery (1 min), retention sweeps + auto-suspend (daily) |
| **Both instances on a build from 2026-10-12 or later** | the wire changed then (bug hunt): handshakes are signed by the document's key, and discovery and proposals name their link. An older peer's handshake is `403`, and a multi-link peer's unscoped poll is `400 scope_required` (`docs/federation-design.md` §2.1, §3.3) |

## 2. Enable federation (each instance)

```bash
# 1) mint the instance identity (once) — never in git; on production, never in .env either (§P)
python manage.py federation_keygen        # → FEDERATION_PRIVATE_KEY

# 2) environment
FEDERATION_ENABLED=1
FEDERATION_PRIVATE_KEY='<private JWK from keygen>'
SITE_URL=https://exchange.parish-a.example      # EXACT public base URL
FEDERATION_LOCALITY="Dublin-North"              # coarse label only — never an address

# 3) restart, then register the schedules once
python manage.py shell -c "from apps.federation.tasks import register_schedule; register_schedule()"
```

Verify: `GET https://<instance>/.well-known/umi-federation` returns a signed instance document;
`manage.py check --deploy` still reports 0; the admin Federation page (Community Settings →
Federation) shows this instance's key thumbprint.

## 3. The handshake ceremony (two humans, one phone call)

Roles: **Admin A** (the home community) and **Admin B** (the peer). Both open
`c/<community>/federation/` and keep the page visible — it shows their **own key thumbprint**.

1. Admin B enters A's base URL → **Fetch & request**. The page reloads with the one-time
   **12-character pairing code pinned in a card** ("Pairing code — shown only once"). It expires
   in 24 hours and is not rendered again after this page view — **write it down before leaving
   the page**.
2. **Phone call (the MITM kill, §3.3):** B reads A the pairing code AND B's thumbprint; A reads
   back the thumbprint shown in A's *Inbound requests* panel. **They must match verbatim.** Any
   mismatch → stop, revoke, investigate.
3. Admin A enters the code → **Verify & approve**. The signed confirm activates the link on both
   sides automatically. Both pages now show the link **Active**.
4. Verify in the audit log (both sides): `fed.link_requested` + `fed.link_approved`.

## 4. Share the pilot record (member-facing UI — §4.1 one-action consent)

Sharing is done by the record's **owner** in the UI; the share action IS the digital consent
capture (§4.1):

1. The consenting member opens **their own** need (or offer) detail page. Below the record sits
   the **"Share beyond this community"** card — one row per linked community
   (`templates/federation/_share_panel.html`; only the owner sees it, coordinators cannot share
   on a member's behalf).
2. They press **Share** next to the peer. That single action records a digital `Consent`
   (scope `federated_share`), mints the `FederatedShare` + signed receipt, and flips the record's
   `share_scope`. The card and the confirmation message state plainly: only the outline travels —
   category, urgency, general area — never name or contact details, until a match they accept.
3. **Stop sharing** on the same card revokes the share and sends the peer a signed delete-request
   (§4.3); the peer's shadow dies by tombstone/TTL. The consent itself stays the member's to
   revoke from their consent page.
4. Verify: audit `fed.share_created` on the home instance; the share counts in
   `manage.py federation_status`.

Only redacted fields ever cross at this stage (category, urgency, coarse locality, week bucket).

### Appendix — shell fallback (pre-UI path, kept for emergencies)

If the UI is unavailable, the same share can be made via shell on the record's home instance.
The member's **verbal consent must be real** — record who consented and when in the consent row:

```bash
python manage.py shell
>>> from django.contrib.auth import get_user_model
>>> from apps.consent.models import Consent
>>> from apps.federation import sharing
>>> from apps.federation.models import FederationLink
>>> from apps.needs.models import Need
>>> user = get_user_model().objects.get(username="<the consenting member>")
>>> link = FederationLink.objects.get(status="active")
>>> need = Need.objects.get(pk="<need uuid>")
>>> Consent.objects.create(participant=user, granted_to=link.remote_community_label,
...     grantee_type="community", grantee_id=link.remote_community_uuid,
...     scope=["federated_share"], purpose="Dark-launch pilot share", method="verbal")
>>> sharing.share_record(need, link, actor_user=user)
```

## 5. Drive the lifecycle (the rehearsed checklist)

On the **offer-side** instance, after the next 15-minute poll (or
`shell -c "from apps.federation.tasks import poll_all_active_links; poll_all_active_links()"`):

| Step | Where | Verify |
|---|---|---|
| Shadow appears | offer side: feed → "Beyond this community →" | card shows peer pill + category/urgency/locality; **no names, no free text** |
| Offer to help | same page, picker | only the member's own active offers listed |
| Proposal crosses | automatic on send | need side audit: `fed.proposal_received`; match appears with proposer "<peer> (federated)" |
| Accept | need side: requester's match page → Accept (consent modal states contact will be shared) | within ~1 min (outbox): offer side `fed.match_event_received`, both sides `fed.contact_disclosed` |
| Contact visible | offer side: "Across communities"; need side: match detail | each party sees ONLY the other's `contact_dict`; every render audited (`read match_contact`) |
| Fulfil | need side match page | offer side mirror flips Fulfilled; offer released to `fulfilled`; `contact_expires_at` set BOTH sides (72 h shred grace) |
| Retention | after 72 h (daily sweep) | `fed.contact_shredded` both sides; contact gone from both UIs |

## 6. Watch during the launch

Two Stage E commands back this section (run inside the app container):
`manage.py federation_status [--json]` — links (active/unreachable/suspended), outbox depth +
oldest pending age, retention debt (contacts in grace / overdue for shred), live shadows; warns on
each problem. `manage.py federation_envelope_status` — envelope census of the federation payload
columns; **run it before and after every KEK rotation** (`rotate_keks` covers the federation DEKs).
`scripts/monitor.sh` probes `/.well-known/umi-federation` when `FEDERATION_WELLKNOWN_URL` is set;
point an **UptimeRobot keyword monitor** at the same URL (keyword: `umi_federation`) — the free
tier supports keyword matching, which is what catches a 200 that is not actually healthy.

- `fed.sig_rejected` (reason `bad_iat` → NTP; `bad_htu` → SITE_URL/proxy mismatch).
- `fed.peer_unreachable` — backoff runs 1 min → 4 h; after 7 days unreachable the link
  **auto-suspends** (`fed.link_suspended`, coordinators notified; Resume is one click and resets
  the episode).
- Volume sanity: per-peer caps are discovery 60/h · proposals 30/h · revocations 60/h ·
  events 120/h · sync 120/h — a pilot should never approach them.

## 7. Rollback (safe-fail, any time)

1. **Pause:** suspend the link (either side) — all traffic stops immediately, keys kept.
2. **Sever:** revoke the link — terminal; cascades this link's shares to revoked and cancels
   in-flight federated matches locally; peer's shadows die by tombstone/TTL (≤7 d).
3. **Vanish:** `FEDERATION_ENABLED=0` + restart — every federation route disappears.
   **Retention sweeps keep running with the flag off** — stored contact still shreds on schedule.
   On production a restart is not enough: §P5.
4. Cross-instance erasure is cooperative by design (§4.3): a revoked share also sends a signed
   delete-request; verify the peer's `fed.shadow_shredded` if you need it now rather than at TTL.

## P. The production instance (DRAFT, 2026-12-06)

> **Draft for the steward's review. Nothing in this section has run.** Sections 0–7 are the
> procedure; this is what differs on the production droplet (`reciprocalaid.network`) under the
> key-custody design (`docs/key-custody-design.md`). The droplet's `.env` holds no keys: they
> are decrypted on the steward's laptop and reach the app and the worker as a file on tmpfs
> (`UMI_SECRETS_FILE`).

### P0. Blocked today: the federation key has no safe way in

- **The key file takes four names.** `SECRET_FILE_NAMES` in `config/settings/base.py` allows
  `SECRET_KEY`, `ENCRYPTION_KEY`, `ENCRYPTION_KEYS` and `BLIND_INDEX_KEY`, and skips any other
  line without a word. A `FEDERATION_PRIVATE_KEY` line there never arrives, and with
  `FEDERATION_ENABLED=1` `production.py` refuses to boot. That failure is the safe one.
- **The droplet's `.env` is not a way in,** though §2 once read that way. The app and the worker
  read `env_file: ../.env`, so the private key would sit in plaintext on the droplet disk and in
  each container's on-disk config for the container's lifetime: the residue that ethics-gate box
  3 closed for the other keys on 2026-11-02 (`docker/docker-compose.prod.yml`, the comment on
  its environment block). `scripts/deploy-with-keys.sh` refuses a `.env` carrying the other
  keys, and not this one.
- **The fix is code, under its own review:** add `FEDERATION_PRIVATE_KEY` to
  `SECRET_FILE_NAMES` and pin it in `tests/test_secrets_file.py`, and add it to the rig's
  `KEY_NAMES` so a `.env` carrying it is refused. Merge and deploy that before P3.

### P1. Fictional records only until the ethics gate passes (proposed; the steward's call)

Identifying data first crosses at §5's Accept: each party's contact details go to the other
instance (the protocol's §8.2 exchange). Production's content is fictional, but its accounts are
not all fictional (`docs/ethics-and-safety.md` Part 4). Until all six gate boxes hold, share only
seeded demo records (the `@demo.invalid` accounts) on both sides, so the exchange carries
fictional contact details. Real members' records wait for the gate.

### P2. The partner instance

A dark launch needs a second instance that someone else runs. It needs everything in §1, and:

- its own host, HTTPS hostname, keys and federation key, never copies of this instance's;
- its own Admin B, a different person from this instance's admin: the §3 phone call is what
  defeats a man in the middle, and it proves nothing when one person reads both sides;
- a build from 2026-10-12 or later (§1); the same `main` as production is simplest;
- under P1, seeded demo records of its own to share.

Where it comes from is the steward's decision: (a) a second instance the steward runs, which
costs a second server and domain, or (b) a partner community that runs its own, whose members'
data then falls under the same gate.

### P3. The switch (each step is the steward's hand)

1. **Make the key on the laptop: never on the droplet, never through an agent.** In the repo's
   venv, run `python manage.py federation_keygen` once. It prints the private JWK and the
   thumbprint and writes nothing to disk. Note the thumbprint (`Instance id`; it is public, and
   Admin B reads it back in §3). Move the `FEDERATION_PRIVATE_KEY=` line into the staging file
   a key rotation uses, encrypt it with `scripts/deploy-with-keys.sh encrypt <staging file>`,
   and shred the plaintext (`docs/key-custody-design.md`, the rotation entries).
2. **Non-secret settings go in the droplet's `.env`:** `FEDERATION_ENABLED=1` and
   `FEDERATION_LOCALITY="<coarse label>"`. Leave `SITE_URL=https://reciprocalaid.network` as it
   is. Peers must use exactly that URL: Caddy also answers on `www.`, and a request signed for
   the `www.` host is refused as `bad_htu`.
3. **Apply it with the rig from the laptop,** the way every production deploy runs
   (`docs/deploy-runbook.md`): `scripts/deploy-with-keys.sh deploy`. A `docker restart` keeps
   the container's old environment and would not see the `.env` change, and a plain
   `docker compose ... up -d` starts the containers without keys, so production refuses to boot
   (the compose file's header).
4. **Register federation's schedules once,** inside the app container:
   `python manage.py shell -c "from apps.federation.tasks import register_schedule; register_schedule()"`.
   The `worker` service runs them.
5. **Verify** as §2 says, and: `/health/` healthy, `manage.py federation_status` showing no
   links yet, and `scripts/deploy-with-keys.sh check` still finding no key in `.env`.

### P4. Watch

- §6 holds. Its commands run inside the app container:
  `docker exec docker-app-1 python manage.py federation_status`.
- The keyword monitor in §6 is the steward's to add in UptimeRobot:
  `https://reciprocalaid.network/.well-known/umi-federation`, keyword `umi_federation`.
- After a droplet reboot the key file on tmpfs is gone, and the board stays down until the rig
  runs again. Peers see this instance as unreachable and back off; after 7 days a link suspends
  itself (§6).

### P5. Rollback in production

- Pause and Sever (§7 steps 1–2) are buttons in the UI and need nothing on the droplet.
- Vanish (§7 step 3): set `FEDERATION_ENABLED=0` in the droplet's `.env` and run the rig's
  `deploy` again; a `docker restart` would keep the old environment. Then
  `https://reciprocalaid.network/.well-known/umi-federation` returns 404.
- Keep the worker running after Vanish. Three retention sweeps (shadows, contacts, event
  payloads) are not gated on the flag (`apps/federation/tasks.py`), so stored contact details
  still shred on schedule.
- Keep the federation key in the key file while a link may resume: peers pin its thumbprint.
  Rekey (`docs/federation-design.md` §3.3) is designed, not built, so a new key means revoking
  the link and a fresh §3 handshake.

## 8. Rehearsal evidence (2026-07-06, two local instances, real HTTP)

Handshake via both admin UIs (pairing code + thumbprint read-back) · share + consent + signed
receipt · discovery poll persisted 1 redacted shadow (receipt verified before persist) · proposal
crossed with blind token · authority match accepted through the consent modal · outbox delivered
`accepted` (encrypted payload shredded on ack) · contact exchanged **both directions** and
rendered on both UIs · fulfilled propagated; offer released to `fulfilled`; 72 h grace set both
sides. Audit trail on the need side: `fed.link_requested/approved`, `fed.share_created`,
`fed.discovery_served`, `fed.proposal_received`, `fed.match_event_sent`, `fed.contact_disclosed`.
Offer side: `fed.link_requested/approved`, `fed.proposal_sent`, `fed.match_event_received`,
`fed.contact_disclosed`.

**Known gaps carried into the pilot:** local multi-instance rehearsals must use separate browser
profiles (cookies ignore ports). *(The rehearsal's other two flagged gaps are closed since PR #56:
member-facing sharing is the "Share beyond this community" card on need/offer detail — §4 above —
and the pairing code is pinned in a card on Community Settings → Federation instead of a
vanishing toast.)*
