# Ask this neighbor

> STATUS: **BUILT** on branch `feat/ask-this-neighbor`, 2026-12-01. Approach and design approved by the
> founder the same day.

## Why
Someone who posts a need sees offers that fit, listed under "Neighbours already offering", and until
now could do nothing with them: only an offerer could start a match. The own-need branch of
`templates/needs/detail.html` said "This is your need" where a button would be. Found in the
founder's own testing of the live site.

## The constraint that shapes it
Protocol §8.6 is normative: *"Proposer MUST NOT equal requester"* (`docs/protocol/spec.md:166`). The
reason is the accept rule: the requester may accept a match (the §8.2 authorization in
`MatchUpdateView`), so a requester who could propose could also accept their own proposal, binding a
stranger's offer and revealing its owner's contact with no action from them. **This design keeps
§8.6 as written: the offerer stays the one who proposes.**

## What it does
1. **On your own need,** each offer listed under "Neighbours already offering" has an **"Ask this
   neighbor"** button. After asking, the row reads **"Asked"**.
2. **The ask is a notice to the offerer and nothing else.** No match is created, no contact is shared,
   the offer is not bound. Title: *"{asker} asked about your offer"*. Body: *"Could '{offer}' help with
   their ask, '{need}'? If so, open it and offer it."* The link goes to the need's page.
3. **The offerer acts with the button that already exists.** On that need's page their offer is listed
   under "Your offers that could help" with **Propose Match** (the same suggestion rules run on both
   sides, `apps/needs/views.py`). From there it is the usual flow: they propose, the asker accepts,
   and contact is shared under the usual rules, the vouch rule included.
4. **Guards, the same ones a proposal has:** your own need only (Member and User identity), the need
   still open, the offer active, in this community, not hidden, not your own, not blocked either way,
   only an offer in the need's own or related categories, and only one whose radius reaches the asker
   (the same rule the page uses to suggest it). One ask per need and offer: asking again sends nothing
   and shows no second message.

## As built
- `OfferAsk` in `apps/matches/models.py`: need, offer, created_at, unique per pair
  (`offer_ask_once_per_pair`). Migration `matches/0003_offerask`.
- `MatchAskView` in `apps/matches/views.py`, route `match-ask` (`/c/<slug>/matches/ask/`).
- Notice type `match_requested` (`apps/notifications/models.py`, migration `notifications/0004`).
- `NeedDetailView` supplies `asked_offer_ids`; the own-need branch of the template shows the button or
  "Asked". Each button carries an `aria-label` naming the neighbor and the offer.
- Each ask writes one audit row (`create` / `offer_ask`, keyed on the offer's id, the need's id in
  `details`), as a proposal does. Ids only.
- Tests: `tests/test_ask_this_neighbor.py`, including one that pins §8.6 (the asker still cannot
  propose).

## Non-goals and anti-goals
- **Not** messaging, and **not** a protocol change. No expiry and no take-back in this first version.
- **Must never:** bind the offer, share anyone's contact, reach a blocked person, or reach a hidden post.

## Approaches considered
- **Picked:** the ask is a notice and the offerer proposes. The protocol is untouched; it costs the
  offerer one extra tap.
- **Not picked:** amend §8.6 so the asker may propose and only the other side may accept. One step
  fewer, but it changes a published normative rule and the protocol's conformance tests.
