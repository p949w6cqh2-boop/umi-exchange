# Governance — more than one person, written down

> STATUS: DESIGN + appointment checklist, written 2026-08-11 for ethics-gate item
> "Governance extends beyond a solo steward." Written to be read aloud at a parish board
> meeting. The box ticks when the people below actually hold what this page says they
> hold — not when the page merges.
>
> The gate's own words: done when more than one person holds real authority over the live
> instance — access to the data, custody of the keys, and the power to refuse a demand —
> with a written path for succession and for removing someone who abuses the trust.

## The roles (names to be appointed; titles are the design)

| Role | Who (pilot) | What they actually hold |
|---|---|---|
| **Steward** | Jasiah (founder) | Runs the ministry day-to-day (the pastor's mandate, 2026-08-12) and the software: deploys, admin seat, key custody day-to-day. |
| **Pastor** | the parish pastor | The ministry's authority, not its operator: can HALT the board outright, names and removes coordinators and the steward's ministry mandate, co-holds refusal power. Runs nothing day-to-day. |
| **Keeper of the envelope** | parish office (pastor + one named trustee, e.g. the Sister). **Proposed 2026-10-01: the first coordinator as the trustee, with the pastor.** **2026-10-02: the first coordinator said yes, and the pastor was told and agreed** (both reported by the steward; nothing in writing yet). Pending: the seal, planned for the week of 2026-10-05. | Break-glass custody of the sealed key envelope (see `docs/key-custody-design.md`; the printed instructions are `docs/envelope-instructions.md`). Two-person act to open, always logged. |
| **Coordinators** | named parishioners, gathered by the steward at the pastor's request. **First named by the steward 2026-10-01: a trusted parishioner who helps older neighbours who don't use technology.** **2026-10-02: they made their own account (reported by the steward) and hold a coordinator seat on the live instance** (verified read-only that day: one active membership, role coordinator, community `test1`). The pastor was told and agreed (reported by the steward); his naming in writing is still owed. | Day-to-day care: propose matches, see accepted connections for safety, freeze/remove an account that harms someone (every act on the audit record). |

That table, filled with real names, is the whole point: after it is filled, no single
person is the entire trust boundary — including the founder.

> **Names, since #175 (2026-09-28):** real names stay out of this public repository. The steward
> and the parish office hold who fills each seat; this page records the role and the date. The
> checklist below says "real names" because it predates #175: how that line is met is the
> steward's call.

## The pastor runs nothing

Stated plainly, because it decides whether this design is workable for a busy parish:
**the pastor operates nothing.** At the blessing follow-up (2026-08-12, pastor to steward)
he asked the steward to run the ministry — and that is exactly what this page already
designs. The steward runs the ministry and the software; the pastor holds authority that
only matters in rare moments. His entire burden:

- **Halt** — one phone call, only if something is wrong. No monitoring, no meetings.
- **Refuse** — co-decide only IF a legal demand for data ever arrives. Rare by design.
- **The envelope** — sits sealed in the parish safe. Zero effort unless succession or
  break-glass happens.
- **Serious complaints** — hears a problem about the steward only when the parish office
  cannot resolve it (see the complaint path below).
- **Appoint / remove** — his existing pastoral authority applied to this ministry; not
  new work.

Everything else — the board, the neighbours, the coordinators, the machines — is the
steward's, by the pastor's own mandate. What the pastor may not delegate away is the
backstop itself: if no one but the steward can halt the system, reach the keys, or remove
the steward, then one person is the whole trust boundary again and the gate box this page
exists for cannot honestly tick.

## The powers, explicitly

- **Halt.** The pastor can order the board paused for the parish at any time, no technical
  skill required: one phone call to the steward, and the deploy runbook's stop command. If
  the steward is unreachable, the envelope path exists.
- **Refuse.** An overbroad or unlawful demand for data (subpoena, immigration enforcement,
  bulk requests) is refused by the path already written in `docs/incident-response.md` —
  the steward and the pastor decide together, counsel is engaged before any data moves,
  and affected neighbours are told. Neither the steward alone nor the pastor alone hands
  over data.
- **Freeze.** A coordinator or the steward can freeze an account that is scamming or
  harming someone (incident-response covers the in-person-harm path). Freezes are audited
  and reviewed by the pastor at the next board meeting.
- **Complain past the steward.** A parishioner who has a problem WITH the steward or the
  software goes to the parish office first — the named trustee (e.g. the Sister) is the
  first receiver, a path that does not route through the person being complained about
  and does not land on the pastor's plate by default. The office escalates to the pastor
  only what is serious: suspected abuse of trust, anything touching the steward's mandate.
  The pastor can act on it (see Remove).

## Succession and removal

- **If the steward is gone** (illness, departure, anything): the envelope + the runbooks
  are the hand-over. A successor technologist appointed by the pastor opens the envelope
  (two-person act), rotates keys the same week (`rotate_keks`), and takes the steward seat.
  The software is AGPL and self-hosted precisely so the parish is never hostage to one
  person.
- **If the steward abuses the trust**: the pastor removes the ministry mandate (that is
  his authority, not a technical act), the envelope path + key rotation revoke technical
  hold, and the audit log — which refuses UPDATE and DELETE by design — is the record of
  what was done. The same applies in miniature to a coordinator: named by the pastor,
  removable by the pastor, every sensitive act they took is on the record.

## Appointment checklist (done-when for the gate box)

- [x] Pastor's halt + refusal roles stated to him in these words and accepted (Sept 15
      board meeting is the natural moment).
      *2026-12-08: stated to him and accepted, at the meeting where the envelope was sealed
      (reported by the steward; ticked on his word, not independently checked).*
- [ ] Envelope sealed and in the safe; keeper(s) named in writing.
      *2026-10-01: trustee proposed; contents and printed instructions written
      (`docs/envelope-instructions.md`); not yet sealed.*
      *2026-10-02: the trustee said yes and the pastor agreed (reported by the steward); sealing
      planned for the week of 2026-10-05. Still open: the seal itself, and the keepers named in
      writing.*
      *2026-12-08: sealed, the flap signed by the pastor and the steward (reported by the steward).
      Tested before sealing: the identity sheet, typed back in by hand, opened the key file on the
      stick and matched the keys the live site runs on (the steward's report), and the stick's copy
      was checked byte for byte against the steward's. The named trustee was not there. This line
      stays open until the trustee has signed the outside and the envelope is in the safe; it is not
      reopened for that.*
- [ ] At least one coordinator beyond the steward appointed and holding a real coordinator
      seat on the live instance.
      *2026-10-01: first coordinator named by the steward; the seat waits for their own sign-up
      and the pastor's naming.*
      *2026-10-02: they made their own account (reported by the steward) and hold the seat
      (verified read-only on the live instance). Left unticked: the pastor's agreement is
      reported, not yet in writing.*
- [ ] This page updated with the real names and the date; incident-response cross-checked
      so the names match there too.
- [ ] Then, and only then: tick the governance box in `docs/ethics-and-safety.md`
      (separate commit, steward's merge, pastor informed).
      *2026-11-23: the gate box was ticked on the steward's word, `ATTESTED (unverified)`, ahead
      of the lines above. Each line above stays unticked until its own receipt is recorded here.
      The receipts are in the gate box itself.*
