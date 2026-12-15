# A category can require a verified tag (design, 2026-12-15)

**Key:** the founder's "402", then "yes, flush it out like usual" on the design below. Short design: a small change.

## Why

A parish board keeps categories that put a helper near children (Childcare, Tutoring). The founder's answer for
them was "need tag": keep the categories, and let only a helper whose tag a coordinator has verified help in them.
Today nothing ties a category to a tag (no `required_tag` or similar anywhere in `apps/`), so a tag could be held
and still change nothing.

## Goals

- A coordinator-run board can mark a category as needing one of its own tags.
- In that category, only a member holding that tag with status `verified` can be the helper.
- Anyone can still ask for help in it.

## Non-goals

- A settings page for categories. Categories and tags are both made in the admin today
  (`apps/communities/admin.py:18`, `apps/tags/admin.py:8`); the new field lives there too.
- More than one required tag per category.
- Undoing a match that was already accepted before the helper's tag was revoked.

## Anti-goals (a failure even if it works)

- **Failing open.** A deleted tag, a federated helper, or a path we forgot must never let an untagged helper in.
- Telling an asker which neighbor lacks the tag. Tag status can be coordinators-only.
- Blocking the asker. A parent can always ask.

## Approaches

1. **A required tag on the category, checked in code (picked).** One nullable foreign key on `Category`, checked
   wherever a helper is decided. Cheap, exact, and it cannot be forgotten by a busy coordinator.
2. **Every match in the category waits for a coordinator's OK.** Heavier for everyone, and a person checks a tag
   less reliably than the code does. Not picked.
3. **Show the tag as a badge and let people judge.** Does not meet "need tag". Not picked.

## The design

- `Category.required_tag`: a nullable foreign key to `tags.Tag`, `on_delete=PROTECT` (a tag in use cannot be deleted,
  so the rule cannot silently drop). `Category.clean()` refuses a tag from another community.
- `Category.helper_allowed(member)`: True when no tag is required, else whether `member` holds a `MemberTag` for that
  tag with status `verified`.
- **Who the helper is:** the offer's owner when a match carries an offer, otherwise the member who proposed it (a
  direct volunteer). The category that decides is the **need's**: an offer filed under another category still
  cannot help with a Childcare ask.
- **Checked at four doors:**
  1. Posting or editing an offer in the category (the offer form's validation).
  2. Proposing a match on a need in the category (`MatchProposeView`), including a coordinator brokering one.
  3. Accepting a match (`MatchUpdateView`): checked again, so a tag revoked in between blocks it.
  4. A federated proposal for a need in the category is refused (`apps/federation/matching.py`). A helper from
     another community cannot hold this board's tag. Federation is off in production; this keeps it shut if it is
     ever turned on.
- **What a member without the tag sees** on a need in the category: one plain line where the propose buttons would
  be, *"Helping with Childcare needs a verified Safe Environment tag. A coordinator can verify it."* (the category's
  and the tag's own names). The same words come back if a request reaches the server anyway.
- Coordinators get no exemption as helpers.

## Left to the builder

- The exact wording of the refusal for a coordinator brokering a match for someone else.
- Whether the ask-this-neighbor notice (`MatchAskView`) also refuses. It creates no match, and the offerer's own
  proposal is gated, so leaving it alone is acceptable.
