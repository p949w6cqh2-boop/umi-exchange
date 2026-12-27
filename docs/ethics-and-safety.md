# Ethics & Safety — the harm analysis and the hard gate

> STATUS: policy + risk register, written 2026-07-18. This is the "why and how careful" layer that
> sits above the security docs, not a replacement for them. Where a technical claim appears here, it
> is checked against the code and cited, and anything the code does not enforce is named as a gap.
> Companion docs it points to rather than repeats: `docs/protocol/spec.md` (the normative protocol),
> `docs/threat-model.md` (application layer), `docs/network-security-addendum.md` (infrastructure),
> `docs/umi_dev_security_protocol.md` (dev/host), `docs/privacy-retention.md` (the retention schedule),
> `docs/monitoring-decision.md` (monitoring posture), `docs/incident-response.md` (what we do when
> data is exposed or someone official demands it), and `SECURITY.md` (how to report a hole).

## Why this document exists

UMI is live now, and the reference instance serves made-up people. That is the only reason this can
be written calmly instead of in a panic. Before a single real person's information is entered, we owe
them an honest account of what could go wrong, who could be hurt, and what has to be true first. This
document is that account, and it ends in a checklist that has to pass before any real community
onboards. The checklist is unchecked on purpose. Nothing here is finished.

---

## Part 1 — What this system is: a map of vulnerability

Most software holds preferences and purchases. UMI holds something heavier. By design it is an index
of who in a community is struggling, with what, and where they can be found. A mutual-aid board knows
who asked for food, or a ride to chemotherapy, or help after a partner left. The casework side knows
more, and keeps it for years.

That is not a flaw to be fixed. It is the point of the tool, and it is exactly what makes the tool
dangerous. A shopping app that leaks its database embarrasses people. A tool like this that leaks its
database exposes the people least able to absorb the exposure, and it does so as a single tidy list
that says, in effect, here are the vulnerable people and here is how to reach them. Some of those
people are hiding from someone. Some of them are one disclosure away from losing a job, a home, or a
custody arrangement. The stakes are not measured in inconvenience.

So the honest framing is this. The harm surface today is close to zero, because **the casework side of
the database is empty** — no narrative, need, household or identity has ever been stored. The moment
the first real person's *situation* is entered, the harm surface becomes real and does not shrink
again. Everything in Part 3 is meant to be true before that moment, not after it.

⚠️ **Corrected 2026-09-11: this paragraph used to say "the only people in the database are
fictional."** That was false — real accounts exist, with real email addresses in plaintext. It stayed
false and unnoticed for weeks. See Part 4. The harm-surface argument survives the correction because
it rests on casework being empty, not on the account table; **but the sentence that carried it did
not, and the difference is exactly the kind an overbroad claim hides.**

---

## Part 2 — The assessment

Five questions, answered for UMI specifically rather than in the abstract.

### 1. Who is harmed, and when

- **The vulnerable data subject.** The neighbor who asked for help is the person with the most to
  lose from a breach. Their need is recorded, and on the casework side their story is kept.
- **The third party who never signed up.** When a need is raised on someone else's behalf, that
  person's name is stored, and they did nothing to consent to it. See the consent section below, and
  gate item 5. Today their name is encrypted, but no one asked them.
- **The abuse survivor, at the moment of connection.** The protocol reveals contact details only after
  a match is accepted (§8.2), and that restraint is real and enforced. But acceptance is exactly the
  moment a survivor's location or contact can reach the wrong person if a coordinator account is
  compromised or a helper is not who they claim. The peak moment of the system is also its most
  sensitive one.
- **The coordinator.** The person doing the recording carries knowledge about their neighbors and the
  liability that comes with it. A tool that makes recording easy also makes over-recording easy.
- **The digitally excluded.** The neighbor without a phone or the confidence to use one is served by
  a coordinator speaking for them, which is humane and also the exact point where consent gets thin.

The timing matters as much as the list. Every harm above is theoretical while the data is fictional
and becomes concrete with the first real entry.

### 2. Who this actually benefits, interrogated

It is worth being suspicious of our own good intentions.

- **Today, the main beneficiary is the project.** The live instance proves the thing works. That is a
  real benefit to us and close to zero benefit to any actual person in need, because there are no
  actual people in it yet. We should not confuse a working demo with help delivered.
- **Reciprocity can flatter the giver.** "Iron sharpens iron" is true, and it can also become a story
  the comfortable tell themselves while the person receiving help stays the object of it. The design
  fights this by never naming helpers in public, but the pull is real and worth naming.
- **The already-connected benefit most.** Whoever is closest to a coordinator, most comfortable
  online, and best able to describe their need in a form gets served first. A tool for the margins can
  quietly serve the center.
- **Name who will want the data later.** Not everyone who wants this database will be a neighbor. An
  immigration enforcement request, a subpoena in a custody or eviction fight, a data broker, a future
  owner of the project who did not make its promises. Building the list creates the thing they want.
  Part 3 exists partly because of them.

### 3. Consent

The consent architecture is genuinely strong in places, and it is honest to say so and equally honest
to name where it stops.

**What the code enforces.** Any disclosure beyond a community's own boundary has to be a single,
member-owned action, and on the federation sharing path only the person whose record it is can share
it (`apps/federation/views.py`). Emergency case-opening without consent is not a loophole: it is
flagged, it requires a written justification, it is written to the audit log with the justification
itself redacted, and a database constraint refuses to store a case that is neither consented nor
flagged as an emergency (`apps/casework/models.py`, §3.7–§3.8). A member can revoke consent, which
freezes the case and sends delete-requests to any instance it was shared with (`apps/consent/views.py`,
§3.6/§3.9). These are real mechanisms, not promises on a page.

**Where consent is thinner than the promise.**

- **A coordinator records the consent, and the record now says so.** The protocol says coordinators
  must not consent for a member (§4.1). Until 2026-07-27 the casework intake violated that outright:
  because `Consent.participant` could only be a user, a subject with no account was recorded with the
  *coordinator* standing in as the grantor. The subject could not see it and could not revoke it.
  A consent row can now name a person who holds no account (`consent.subject_person`), with the
  coordinator recorded separately as `recorded_by` — a witness, not the grantor — and the person who
  wrote it down can withdraw it on their behalf. What remains, and cannot be fixed in code, is that a
  verbal yes across a table is still only as good as the coordinator who heard it. A rushed or
  well-meaning volunteer can still record consent that was never really given.
- **The on-behalf-of third party is asked, or shown less.** A person named in someone else's case has
  their name stored encrypted and shreddable. Until 2026-07-27 no consent or attestation was ever
  captured from them, and their full decrypted name was nonetheless the case page's heading. Now a
  case shows only initials, with a line saying plainly that the person has not been asked directly,
  until a consent naming *them* exists (`apps/casework/access.py:subject_display`). Lake 1's
  unrendered on-behalf field, which could only be reached by a hand-crafted POST and which no screen
  ever displayed, has been removed. The protocol requires the name be encrypted (§1) and is silent on
  asking the person; the gate is not.
- **Consent under duress looks like consent.** There is no code concept of duress. Consent given by
  someone who felt they had no choice is recorded identically to consent given freely. A tool cannot
  fix this on its own, but it should not pretend the record proves the freedom.

### 4. What we should exit or unlearn

Habits that served the build and will hurt real people if they carry over.

- **Ship-it urgency.** The reflex that got the instance live is the wrong reflex for onboarding real
  PII. Speed is a virtue in a prototype and a hazard next to a survivor's address.
- **"The code enforces the promise, so we're safe."** The code enforces a lot, and it does not enforce
  everything the marketing of it might imply. Member display names, account emails and phone numbers,
  and the free-text titles and descriptions of needs are stored in plain columns, not encrypted
  (`apps/communities/models.py`, `apps/accounts/models.py`, `apps/needs/models.py`). Account ZIP
  codes (never shown to anyone else, since #210) were on this list until 2026-12-16, when each moved
  under its own data key, the case notes' envelope pattern (migration `accounts 0012`). The
  key-encryption key lives in a file on the same machine as the database. Enforcement is partial, and
  believing it is total is its own risk.
- **Solo custody.** One person holding root, the keys, and the authority to say no is efficient and
  fragile. It is fine for fictional data and disqualifying for real data. See gate items 3 and 6.
- **More features equals more good.** Every feature that stores or reveals more is a larger map of
  vulnerability. Sometimes the ethical move is to build less.

### 5. What futures this could foreclose

- **The good of the data simply not existing.** The safest record is the one never made. Every design
  choice that records more forecloses the version of UMI that held less and was safer for it.
- **The unlogged, relational version.** Before this was software it was neighbors knowing neighbors,
  and that version left no breachable trail. Digitizing it buys coordination and spends
  deniability. That trade should be made on purpose, not by default.
- **Premature canonicalization.** The protocol is stamped v0.1, and freezing a v0.1 too hard can lock
  in the assumptions of the people who happened to build it first. A frozen standard is hard to
  correct later.
- **The trust needed to ever scale.** One bad breach, especially one that hurt a survivor, would end
  the project's ability to earn the trust it needs to be worth building. The future where UMI matters
  is the one it can lose in a single afternoon.

### Beyond the data: scams, strangers, and the meeting

The harms above are about the record. Two more harms live in the use of the board itself, and they
are the ones a real community will hit first. Real solidarity carries these risks, and the honest job
is not to sanitize them away but to make them informed and traceable.

**The board as a target for scammers.** An open, anonymous, money-moving marketplace is a scammer's
natural habitat, and UMI is deliberately none of those things. A Member is an identity within one
community (§1); people join a community through a coordinator and a join code, not through an
anonymous global feed. That closed-by-community shape is the single biggest defense, and it is a
choice to protect, not a feature to loosen. Two commitments follow from it. First, reputation is a
human vouching, meaning coordinator verification and member tags (`apps/tags`), not public stars or
reviews, because reviews get gamed and they shame the person receiving help. Second, and this is
policy, no money ever moves through the platform. UMI brokers a connection, not a transaction. The
moment the board handles a payment it becomes a fraud target and a money-transmission problem, and it
stops being a noticeboard. A neighbor can now report the person they were matched with, block a
neighbor so the two are never matched and are hidden from each other (an offer still waiting between
them ends, and reads like any other no), and a coordinator can durably
remove an abuser (their content leaves the board and their in-flight matches are cancelled) and
reinstate someone later. What is still on the build list: a graduated freeze that is softer than a
full removal, dedupe of repeated on-behalf spam, and throttles against weaponized reporting.

**The stranger at the door.** Some exchanges end with two people meeting in person, and sometimes at a
home. This will happen, and it cannot be engineered away, because people meeting is the whole point.
The protective posture is informed consent plus an audit trail plus no false promise of safety, never
pretend-vetting. The floor is already enforced: contact is revealed only after a match is accepted,
only to the participants and coordinators, and every reveal is logged (§8.2), with only coarse
locality crossing a boundary before that. On top of that floor, the load-bearing commitment is a
plain statement, made in the terms and at the moment of connection: UMI brokers introductions between
neighbors, and it does not vet people, run background checks, supervise meetings, or guarantee
anyone's safety. That sentence is honest and it is protective, because it is the difference between
introducing two neighbors and vouching for a stranger. One design default supports it: lean toward a
neutral or public handoff rather than a home address, especially for higher-risk categories. One gap
used to be named here: accepting a match from a volunteer with no standing offer revealed the asker's
contact to a person the board had not vouched for. That is now guarded, for every helper and not
only that one: a helper, with an offer or without, receives the asker's details only once that
community has vouched for them in person, and until then a coordinator makes the introduction
(`docs/specs/vouch-before-volunteer-reveal.md`; offers included on the steward's call, because posting
an offer first was one step around a narrower rule). A vouch is not vetting either, and the sentence
above still stands: it records that someone here has met them, nothing more. Once both have said yes,
either of them can also share a phone number or an email with the other on the match itself. The same
vouch rule holds there, a block always wins, and coordinators are told that something was shared and
never what (`docs/specs/share-on-a-match.md`). It ends, too: two weeks after a match is marked done its
page stops showing how to reach anybody, and a month after both said yes the two of them are asked
whether it is done (`docs/specs/when-a-match-is-over.md`).
A neighbor who chooses to open their door has real agency; the tool's duty is
to make sure the choice was made knowingly, the reveal was logged, and safety was never oversold.

---

## Part 3 — The gate

**No real community with real PII onboards until ALL of the following are true.** They are unchecked
because they are not yet true. Each item names how you know it is done.

- [x] **Monitoring and alerts are wired.** Done when the uptime pinger is live against `/health/` and a
  silent error or outage produces a real alert to a human within minutes, proven by deliberately
  tripping it once and watching the alert arrive. The posture is already decided
  (`docs/monitoring-decision.md`); this item is about it actually being on.
  ⚖️ **TICKED 2026-11-02 ON THE STEWARD'S WORD — `ATTESTED (unverified)`. Read this before
  counting this box as passed.** His key: *"check gate off because the email pings my phone."*
  - **ATTESTED:** the monitor fires and its alert e-mail reaches his phone as a notification. **His
    reading, and it is a fair one:** this box's concern is an *interrupting* channel, and an e-mail
    that pings the phone is one. The re-open below names *push/SMS*; he reads those as examples.
    ⚠️ Known silent-failure modes of phone-pinged e-mail that SMS does not share: a Do Not Disturb
    rule that holds mail but passes SMS, the spam folder, a mail app that fetches on an interval
    instead of being pushed.
  - ❌ **NOT MET — a trip test the founder does not schedule or watch for.** Never run on this
    setup. The standing key for it exists (`umi-brain` keyring, 2026-09-14). Its receipt: he reports
    the phone alert *before* being told a trip happened.
    ⚖️ *2026-11-10: a real outage on 2026-11-08 was the nearest thing to this test so far, and **it
    is not the receipt.** The monitor read DOWN within minutes, read from its API. But the outage
    entered the record ten hours in, raised by an agent, and when the alert reached the steward was
    never asked (`docs/incidents/2026-11-08-server-off-34-hours.md`, Finding 1). Still NOT MET.*
    ⚖️ *2026-11-12: asked since. `ATTESTED (unverified)`, his words: an alert reached his phone at
    about 5 am that morning and he was asleep; it was a Sunday and he judged it could wait until
    Monday. So an alert did arrive. It is still not this line's receipt, which is his report of the
    alert before anyone tells him, and the agent raised that outage first. Still NOT MET.*
  - ✅ **MET 2026-11-03 — a periodic liveness check on the monitor itself.** ~~❌ NOT MET.~~ It runs
    **hourly from the steward's laptop** (`umi-liveness.timer`, which catches up after a power cut).
    Its first scheduled run (2026-11-03 15:00 EST) read `LIVENESS OK` on the strict rule, via push. A
    failed or stale verdict leads the 07:00 brief, and a verdict that **flips** pushes to the
    steward's phone (test received, his word quoting its text). History: `scripts/monitor_liveness.sh`
    was built 2026-11-02 and was **not running** ~~: no API key, not in cron~~ on a schedule yet. ⚖️
    *2026-11-03: it runs from the steward's laptop (his call), the Read-Only key is in place there,
    and the timer is not; ✅ the v3 API reads the e-mail contact `Active`, which is consistent with
    the attestation above (a contact being active is not proof an alert arrives, so this ticks
    nothing).* ✅ *Later 2026-11-03: the steward attached **Push** to the monitor, and v3 reads it
    `Active` and attached. That is an interrupting channel in the sense the re-open asked for,
    **read off the API, not attested**, and with it the check passes on its strict default rule. The
    first leg is therefore no longer resting on the e-mail reading alone. The trip test above is
    still the only proof an alert actually arrives.* On the e-mail-only setup it had to
    run with ~~`UMI_NON_INTERRUPTING_TYPES=5`~~ `UMI_NON_INTERRUPTING_TYPES=Webhook` (v3 type names,
    2026-11-03), **reason: the founder's phone notifies on alert e-mail**
    — otherwise it correctly flags e-mail-only. The script's own default stays strict, because this is
    a reference implementation and another community's inbox may not ping anyone.
  - 📌 **The agent recommended leaving this unticked until the two legs above landed; the steward
    chose to tick it now.** Recorded so the trade is his and visible. This box has been ticked once
    before ahead of its evidence (the re-open below is what that cost), so **a future reader should
    treat the two ❌ lines as open work, not history.**
  🔴 **RE-OPENED 2026-09-11 — this box was ticked and the property it asserts then failed for eight
  days.** The production droplet was powered off on 2026-09-03 and destroyed on 2026-09-05, and no
  human was told until the outage was found by hand on 09-11 during unrelated work. Full write-up:
  **`docs/incidents/2026-09-05-droplet-destroyed.md`**.
  **What was wrong with the tick, not merely with the setup:** the runbook's steps 2 and 4 (mobile
  **push** as the interrupting channel, and both contacts attached) were never done, so email was
  the only path — and this box's own proof, a deliberate trip test, is *watched by definition* and
  therefore cannot detect an unwatched channel. **Before this box is ticked again it must require an
  interrupting channel (push/SMS), a trip test the founder does not schedule or watch for, and a
  periodic liveness check on the monitor itself.** The 2026-08-18 trip test remains a valid receipt
  for *detection*; it was never a receipt for *reaching a human who was not expecting it*.
  **Prior tick, kept for the record — 2026-08-18. Receipt: `docs/monitoring/trip-test-2026-08-18/`.** `app` was stopped on
  the droplet, the site returned 502 for **6m 06s**, and both alerts arrived — DOWN in ~3.5 minutes,
  recovery in ~2.5 minutes — each naming `Checked URL: https://reciprocalaid.network/health/`. An
  independent 15-second poll ran throughout and corroborates the emails.
  🔴 **What this box was actually protecting against, learned the same day it closed.** The monitor
  had existed and been detecting correctly for over two weeks while the **E-mail notification
  channel was switched off**. In the 30 days before that was found: **84.416% uptime, 4 incidents,
  4d 19h 56m down, and not one of them reached a human.** Detection working with alerting silently
  disabled is worse than no monitoring, because it produces confidence without coverage. **That is
  why this box asks for an alert to be *watched arriving* and not merely for a monitor to exist.**

- [x] **Backups are tested with a real restore, and the retention promise is verified.** Done when a
  backup made by `scripts/backup.sh` has been restored into a scratch database and its contents
  checked, and the 30-day retention (`RETENTION_DAYS` plus the B2 lifecycle rule) is confirmed to work,
  meaning old backups actually disappear on schedule. An untested backup is a guess, not a safety net,
  and unbounded backups quietly defeat crypto-shred.
  **Tooling ready 2026-07-27; the box stays open because nobody has run it yet.** `scripts/dr_sim.sh`
  already existed and already refuses to touch prod, but it was referenced in **zero** documents, could
  only pull from B2 (so an instance without a bucket could not rehearse at all), and **passed on a row
  count of zero** — an empty restore reported success. It now restores from an explicit file, B2, or
  the newest local backup; fails when the restore has no communities or members; asserts a known
  community via `DR_EXPECT_SLUG`; and is written up in `docs/deploy/vps-runbook.md` §9.1 with the
  retention check in §9.2. Guarded by `tests/test_dr_rehearsal.py`.
  **What closes it is a person running it**, on the droplet, and pasting the output: the rehearsal
  itself, and confirmation that old backups actually disappear — locally *and* in B2, where
  `backup.sh` deletes nothing and relies on a bucket lifecycle rule that must be created by hand and
  **does not exist yet**.
  **✅ CLOSED 2026-07-29 — run by the founder on the droplet, output pasted and agent-verified.**
  The rehearsal ran **twice** into a scratch database: (1) newest local backup — restore succeeded,
  `migrate` applied the pending `consent.0005` (the backup honestly predated that evening's deploy
  migration), then `migrate --check` exit 0; (2) the **first-ever B2 object**
  (`umi-backups/umi-20260729-194609.sql.gz`), pulled back down and restored — 5 communities,
  16 members, `st-brigids` present, `migrate --check` exit 0 first try. Retention: local prune
  observed live; the B2 lifecycle rule now exists and was verified by
  `aws s3api get-bucket-lifecycle-configuration` (Expiration 30 days, prefix `umi-backups/`,
  Status Enabled — matches `RETENTION_DAYS`). Found and fixed on the way, because the box was
  honest: **B2 had never been provisioned** (creds empty since deploy; zero off-box copies existed
  until this night), **no backup cron existed** (installed 2026-07-29, append-form), and
  `backup.sh` could skip the remote leg silently (**#130**: creds now self-load from `.env`,
  partial config is a hard error, `BACKUP_REQUIRE_REMOTE=1` makes a local-only night exit red).
  That caveat is now closed: `dr_sim.sh` gained a **docker mode** (`DR_DOCKER=1`) that routes psql
  and `manage.py` through `docker compose exec`, so the script runs on the dockerized droplet
  itself rather than being executed by hand through the containers. Docker mode carries a guard
  host mode does not need — inside the db container `localhost` IS the production server, so the
  database *name* is the only separation, and it refuses a target matching either `DATABASE_URL`
  or `POSTGRES_DB`. Guarded by `tests/test_dr_rehearsal.py` (16).
  **✅ RUN, AND IT PASSED, on the droplet 2026-07-31 01:46 UTC** — docker mode, pulled from the
  real B2 off-box copy (`umi-20260730-080423.sql.gz`), restored into `umi_scratch`: 5 communities,
  16 members, 7 needs, 6 offers, 17 audit rows, the known record `st-brigids` present, and
  `migrate --check` clean. First time the script has done its own job where the disaster would
  happen.
  **The first attempt FAILED, and that is the receipt worth keeping.** #135 passed 1218 tests,
  CI 3/3, lint, semgrep, deploy check, and a read-only check that every command it builds resolves
  on the droplet — and it still could not reach the database, because one URL cannot serve both
  containers (`localhost` is the server inside `db` and the app itself inside `app`). It then
  reported the failure as "pending migrations", sending the operator to inspect production's
  migration state rather than the script. Fixed in #137. Nothing short of running it would have
  found either. **A backup verified by reasoning is not a verified backup.**
  **Since 2026-12-27 each copy is locked before it is written**, to a key the droplet does not hold
  (`docs/key-custody-design.md`, Tenth entry). So the rehearsal moved to the computer that holds the key,
  and it now proves one thing more: that the key opens the copy.

- [x] **Key custody is separated from root and is not all held by one person.** Done when the
  key-encryption key no longer sits in a plaintext file beside the database under the same root
  account, so that compromising the host alone does not hand over the key, and when at least two
  distinct roles are required to reach it. Today the key and the data it protects live on the same
  machine, which means whoever gets the machine gets both.
  **Progress, recorded 2026-10-08 (`docs/key-custody-design.md`):** the custody rig has been armed
  on production since 2026-09-11 (#164, #165). The droplet `.env` holds no keys, deploys decrypt on
  the steward's laptop, the key ciphertext rides beside every backup (#196), and a rotation ran on
  production on 2026-10-01 (#199). ~~**Two things keep this box open.** Docker still holds the keys in
  the app container's config on the droplet disk for as long as the container exists, so
  compromising the host still hands over the key; and~~ ⚖️ **2026-11-03: ONE thing keeps this box
  open.** The Docker residue is closed and **verified by inspection on the droplet**: no container's
  on-disk config carries a key any more (`docs/key-custody-design.md` Sixth entry). What remains is
  the second role: the sealed envelope in the parish safe with its two keepers is not in place yet.
  ⚖️ **2026-11-10, three things since, and the box is still open on the envelope alone.** All three
  keys were rotated on production on 2026-11-03, through the rig (Seventh entry). The server's first
  real restart under this design came on 2026-11-09, and the rig brought the board back (Eighth
  entry). And one correction to the line above: "no container's on-disk config carries a key" was
  true, but two forgotten copies of `.env` in `/root` still held live keys in plaintext until that
  same night's rotation, and were only removed on 2026-11-09. The design's done-when list carries
  the correction.
  ⚖️ **2026-12-08: the envelope is sealed, and the box stays open on its second keeper.** It was
  sealed with the flap signed by the pastor and the steward (reported by the steward). Before
  sealing, the identity sheet, typed back in by hand, opened the key file on the stick and matched
  the keys the live site runs on (the steward's report), and the stick's copy was checked byte for
  byte against the steward's. The named trustee was not there. The box stays open until the trustee
  has signed the outside and the envelope is in the parish safe; it is not reopened for that.
  ⚖️ **2026-12-08, later that day: ticked on the steward's decision, without the trustee's
  signature.** The envelope went into the parish safe that day (reported by the steward). The named
  trustee will not sign the outside (reported by the steward the same night), and the steward ticked
  this box without that signature. The envelope's written rule for opening it is unchanged: two
  people together, the pastor and the named trustee (`docs/envelope-instructions.md`). The envelope
  line in the appointment checklist of `docs/governance.md` stays open.

- [x] **There is a written incident, breach, and legal-request response plan.** Done when a document
  exists that names who is notified and within what timebox when data is exposed, who decides to refuse
  an overbroad or unlawful demand for data (including a subpoena or an ICE request) and by what path
  that refusal is made, and how affected neighbors are told. It also has to cover a meeting that goes
  wrong in person and a report of a scammer or an abuser on the board: who a neighbor tells, who can
  freeze or remove that account, and what the coordinator does next. The refusal and escalation paths
  have to be explicit and decided in advance, because they will be needed on the worst possible day.
  **Written 2026-07-27: `docs/incident-response.md`.** It names the roles and admits all of them are
  one person today; gives the exposure clock (immediate → 1h containment → 24h facts → 72h tell the
  affected → 7d tell everyone) and a draft letter in the board's own voice; sets out the four kinds of
  paper someone can arrive with and what each actually compels, with the judge-signature test for
  telling a judicial warrant from an ICE Form I-200; gives a holding sentence for whoever is standing
  there; puts the refusal decision with the steward, in writing, never on the spot. Guarded by
  `tests/test_incident_response_plan.py`.
  **Two things it does not pretend:** the sections marked ⚖️ need a lawyer before they are relied on,
  and ~~there is no scoped legal-hold switch in the code~~ **a scoped legal hold now exists
  (2026-10-01, `docs/specs/legal-hold.md`)**: a hold covers one case, person, need, community or
  everything, and erasure continues for everyone it does not cover. Backups still pause by hand.

- [x] **The consent flow honestly handles the on-behalf-of third party, and the board states its own
  limits.** Done when a need or case that names a person who is not a user either captures a real path
  to their attestation or consent, or visibly limits what is stored and shown about them until they can
  consent, closing the §1/§4.1 gap in code rather than only in policy. Done, too, when the terms and
  the connect screen say plainly that UMI brokers introductions and does not vet people, run background
  checks, supervise meetings, or guarantee safety, and when reporting or blocking a member is possible
  from the board itself.
  **Closed 2026-07-27.** Both routes, not one: `Consent.subject_person` lets a record name a person
  who holds no account, with `recorded_by` naming the coordinator as witness rather than grantor
  (ending the §4.1 violation), and `access.subject_display` shows only initials plus a plain line —
  *"this person has not been asked directly"* — until a consent naming them exists. The terms page at
  `/terms/` and the connect screen both carry the sentence, the accept dialog carries it *before*
  contact is exchanged, and report/block now hang off need and offer detail with the block list linked
  from settings and the moderation queue from the dashboard. Evidence:
  `apps/casework/tests/test_onbehalf_consent.py` (16) and `tests/test_board_states_its_limits.py` (10).
  What this does **not** fix: a verbal yes is still only as good as the volunteer who heard it.

- [x] **Governance extends beyond a solo steward.** Done when more than one person holds real authority
  over the live instance, meaning access to the data, custody of the keys, and the power to refuse a
  demand, with a written path for succession and for removing someone who abuses the trust. One person
  as the entire trust boundary is not governance, it is a single point of failure with good
  intentions.
  ⚖️ **TICKED 2026-11-23 ON THE STEWARD'S WORD — `ATTESTED (unverified)`. Read this before
  counting this box as passed.** His key: the gate is at five, and the fifth is this box.
  - **ATTESTED:** the governance in `docs/governance.md` is in place: more than one person holds
    real authority over the live instance. The written path for succession and removal has been on
    that page since 2026-08-11.
  - ⚠️ **Not individually attested:** the four lines of that page's appointment checklist (the
    pastor accepting halt and refusal in those words; the envelope sealed and its keepers named in
    writing; the coordinator's naming in writing; the page and the incident plan cross-checked).
    Each stays unticked there until its own receipt is recorded.
    *2026-12-08: the first of the four, the pastor accepting halt and refusal, is ticked there on
    the steward's word (`ATTESTED (unverified)`). The envelope is sealed, and its line stays open
    on its second keeper (the box above).*
  - ⚠️ **One leg is shared with key custody, which is still open.** "Custody of the keys" is part
    of this box's done-when, and the box above still waits on the sealed envelope. Until the
    envelope is in the safe, this box's own definition is not fully met. Its receipt is the key
    custody box closing.
    *2026-12-08: that receipt is in. The key custody box is ticked, on the steward's decision, with
    the envelope sealed and in the parish safe and without the named trustee's signature, which the
    trustee will not give (both reported by the steward).*

---

## Part 4 — The bright line

🔴 **CORRECTION, 2026-09-11 — the line has already been crossed, quietly, and this section said
otherwise.** The sentence below was written about the *seeded content* and read by everyone —
including the agents writing these docs — as covering the whole database. **It does not.**

**What is true:** the board's **content** is fictional. St. Brigid's, its needs, offers, matches and
pages are all seeded (`seed_demo_parish`). **Casework carries nothing at all** — `people_person`,
`households_household`, every `casework_*` and every `federation_*` table is **empty**, verified by
row count on 2026-09-11. No narrative, no identity, no on-behalf-of name has ever been stored.

**What is not true:** the **accounts** are not all fictional. Of 22 user rows, roughly seven carry
real, working email addresses at real providers. Several are the steward's own. **At least three
appear to belong to other people** (inferred from the addresses, not confirmed with those people),
and one has the shape of an automated signup — which also means **public registration is being found
by bots.** Account email is deliberately stored in plaintext (Part 2), so these were plaintext in
the database that was destroyed on 2026-09-05 and are plaintext in the restored one.

⚖️ **Proportion, stated in both directions so this is neither minimised nor inflated:** an email
address is not a casework note, and no parishioner's need, situation or identity has ever been in
this system. **But "no real person's information enters the live system before the gate is met" was
already false when it was written,** and nobody noticed — which is the same shape as the outage in
`docs/incidents/2026-09-05-droplet-destroyed.md`, where a thing that had stopped being true kept
being asserted for eight days.

📌 **The lesson this section now carries: a bright line needs a check, not a sentence.** ✅ **As of
2026-09-14 something counts:** `python manage.py bright_line` (`apps/accounts/management/commands/`).
It reports two things and treats them differently on purpose. **Registrations** — seeded
(`@demo.invalid`) vs everything else — are *reported*, never failed on: they are already non-zero,
and a permanently red check teaches its reader to ignore it. **Sensitive rows** — every model in
the `people`, `households`, `casework` and `federation` apps — are *failed on*, **exit 2**, because
they are zero today and this paragraph's whole claim is that they stay zero until the gate closes.
Counts only; the output never carries a name or an address, so it can land in a ledger. **It runs
in the weekly `/stats-pull` walk and its block goes into that pull's ledger — a number a human reads
every week, which is the only kind of check this document has learned to trust.**
⚖️ *2026-12-09: once an instance's own gate is met, it may set `BRIGHT_LINE_OPEN`, and the check then
reports sensitive rows instead of failing on them. The setting is off by default, so no instance
inherits an open line by upgrading; unset, the check fails exactly as above.*

---

**The reference instance at reciprocalaid.network serves fictional demo *content*, and the casework
side holds nothing at all. It stays that way until every box in Part 3 is checked.** The current
demo is the fictional St. Brigid's parish. **No real person's casework, need, household or identity
information enters the live system before the gate is met**, and the demo credentials are rotated
before any real community is onboarded.
⚖️ *2026-12-09: every box in Part 3 is checked (#272; boxes 1, 3 and 6 on the steward's word). That
night, after a backup, the reference instance's demo content and every account were deleted, 373
rows, the seeded parish and its demo credentials with them, so a real community starts on an empty
instance. Its data may now enter, under the controls Part 3 lists.*

This is policy, not a preference. The line between fictional and real data is the whole safety story
right now, and it stays bright. If you are unsure whether an action would cross it, treat it as
crossing it and stop.

### The sign-up country gate processes location, so it is named here

`docs/specs/geolocking.md`, built 2026-10-01. **Off in the code; on only in a deployment's own
`.env`.** When on, it looks up the country of a request to `/auth/register/` (and `/admin/login/`
only if opted in) from the reverse-proxy-set client IP.
- **The country is used for one decision and dropped.** It is never stored or logged beside an IP.
- **Count mode stores per-country integers and nothing else.**
- **It FAILS OPEN.** A missing or unreadable database, or an unknown country, lets the person
  through, because a broken lookup must never lock real people out.
- **It gates sign-up only, never reading.** Someone outside the area is shown how to run their own
  board.
- **Honest limit:** a VPN defeats it in one click. It is a speed bump, not a wall.

### Casework mail goes only to a proven address

`docs/specs/email-confirmation.md`, built 2026-09-28 (#174). The daily follow-up digest is the one
email the sensitive lake sends. Nothing in it decrypts, but follow-up **titles** are a coordinator's
own plaintext ("Call Maria about the eviction hearing"), so a mistyped address would send case detail
to a stranger.
- **It mails only an address its owner has proven by clicking a link** (`deliverable_email`,
  `apps/casework/tasks.py`). An unproven address gets no email; the reminder still lands in the app.
  Tested: `apps/casework/tests/test_consent_and_access_guards.py::test_digest_withholds_email_from_an_unproven_address_but_keeps_the_notice`.
- **A test fails the build if any sender builds a recipient from the raw address**
  (`tests/test_email_confirmation.py::test_no_sender_builds_a_recipient_from_the_raw_address`).
- **Honest limit:** a proven address can still be a shared family inbox. Proving an address shows
  who controls it, not who reads it.

### A listed community tells the world it exists

`docs/superpowers/specs/2026-12-16-community-directory-opt-in-design.md`, built 2026-12-16 (the
founder's "416"). The page `/communities/` is public and shows every community a coordinator or admin
chose to list.
- **Off for every community until someone in it ticks the box** (`Community.listed`, default False).
  Existing communities were not listed by the change.
- **It shows the name and the description, and nothing else:** never the invite code, a member, a
  count, or an area. Tested: `tests/test_community_directory_416.py`.
- **Joining still takes the code from a person.** Listing opens no route for a stranger to contact
  anyone.
- **The choice is audited** as a flag on the `community.updated` row, not as free text.
- **Honest limit:** the name and description are whatever the coordinator typed. A description that
  names a street, a meeting time, or a person publishes it. The settings page says what will show.

---

## What this document claims, in one honest paragraph

⚖️ *Rewritten 2026-12-08 to match the six boxes of Part 3. The paragraph as first written on
2026-07-18 is kept below it, struck through, so the change shows.*

Enforced today, and checked against the code: envelope encryption with crypto-shred over the
subject-of-care identity fields, casework narratives, on-behalf-of names, and federation payloads; an
append-only audit log that stores IP addresses only as salted hashes; owner-only consent on the
federation sharing path; an emergency case-opening path that is flagged, justified, audited, and
constrained at the database; consent that can name a person with no account, with the coordinator
recorded as a witness and never as the grantor; a person named in someone else's case shown only by
initials until a consent naming them exists; and casework mail sent only to an address its owner has
proven. In operation, by the gate's own receipts: an outage alert reaches a person; a backup has been
restored for real and its retention checked; a written plan covers a breach, a demand for data and a
meeting gone wrong; more than one person holds authority over the live board; and no key sits in a
file on the server's disk, because deploys decrypt them on the steward's laptop, with a sealed spare
in the parish safe (reported by the steward) for the pastor and the named trustee to open together.
Not yet true, and named here as gaps: a verbal yes recorded by a coordinator is only as good as the
person who heard it; consent under duress is indistinguishable from free consent; revoking consent
does not itself shred data; while the server runs, the keys are in its memory, and a full compromise
of the running host can still read them (`docs/key-custody-design.md`); several fields including
member names and account contact details remain in plaintext; and it all runs on one machine. The
gate in Part 3 reads six of six. Three boxes rest on the steward's word: box 1, with its unannounced
trip test still to run; box 6; and box 3, ticked on his decision without the named trustee's signature
on the envelope, which the trustee will not give. Each box says how it is known to be done.

~~Enforced today, and checked against the code: envelope encryption with crypto-shred over the
subject-of-care identity fields, casework narratives, on-behalf-of names, and federation payloads; an
append-only audit log that stores IP addresses only as salted hashes; owner-only consent on the
federation sharing path; and an emergency case-opening path that is flagged, justified, audited, and
constrained at the database. Not yet true, and named here as gaps: coordinators can record consent on
a member's behalf in casework; on-behalf-of third parties are never asked to consent; consent under
duress is indistinguishable from free consent; revoking consent does not itself shred data; the
key-encryption key sits beside the data with no separate custody; several fields including member
names and account contact details remain in plaintext; and the operational posture, one machine, one
person, untested backups, no written breach or refusal plan, is not yet ready for real people. The
gate in Part 3 is the list of what has to change first.~~
