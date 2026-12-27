# When a match is over

> STATUS: **BUILT** 2026-12-26 (keys 682 and 699), for every community. Live wherever migrations `accounts 0013` and
> `matches 0007` have run: they add three empty columns.

## Why
Two neighbors who both said yes can see how to reach each other. That is what the match is for, and it should end
when the match does. So it needs two things: a day when contact closes, and somebody asking whether the match is done.

## Contact closes two weeks after it's done
| The match | How to reach each other, on its page |
|---|---|
| Waiting for a yes | not shown |
| Both said yes | shown to the two of them and to coordinators, for as long as it is on |
| Marked done | still shown for two weeks, and the page says until which day |
| Done longer ago than that, or with no date on it | not shown, and the page says that it has closed |
| Cancelled, marked not done, run out | not shown |

- **A number or an address that came after the match was done is never shown there.** The page reads as it does for
  anyone who shares none. An account keeps the day its number came (`User.phone_changed_at`; empty for the one it
  joined with), and the day its email was first confirmed.
- **What someone shared on the match itself ends with it** (`share-on-a-match.md`).
- It is worked out each time the page opens (`Match.contact_open`). A job could fail and tell nobody.
- Two weeks is long enough to say thank you or bring back the dish. The pages say it beforehand: in the box that asks
  "Accept this match?", in the box that shares a number, and beside the button that marks it done.

## After a month, "Is this one done?"
A month after both said yes, the two of them are asked, on the match page and in the first card on their home page.
"Yes, it's done" marks it done. "Not yet" answers for both, and the month starts again.

- **It is never closed for them.** A lift every Tuesday is still going on.
- **One notice for each time of asking**, to both, with an email where they have one. Nobody is named in it. It comes
  from the daily job that already closes offers nobody answered (`expire_stale_proposals`), so there is nothing to
  register. If the job stops, the question is still on their pages.
- Coordinators aren't asked, and don't see that the question is there. The match belongs to the two of them.
- `Match.not_yet_at` is when one of them last said "not yet", and `Match.asked_if_done_at` when this time's notice
  went out. The log keeps `match.not_yet`.

## What it never tells
Nothing here depends on a block, or on what the other person could share and hasn't. Every word is chosen by what the
reader can see and what they share themselves.

## Limits
- While a match is on, a new number is shown, because they need it.
- A coordinator still sees what an ask or an offer shares on that post's own page, for oversight.
- It can't take back what someone has already written down.
- The day a number came is known only for numbers changed since this was built.

## Going back a version
The three columns can stay. An older version of the app doesn't read them.

Tests: `tests/test_when_a_match_is_over.py`, `tests/test_is_this_one_done.py`.
