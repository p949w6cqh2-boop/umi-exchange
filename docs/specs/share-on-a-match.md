# Share a way to be reached, on the match

> STATUS: **BUILT** 2026-12-25 (key 641), for every community. Live wherever migration `matches 0006` has
> run: it adds two empty columns.

## Why
An ask or an offer says how its owner can be reached before they know who will answer, and neither can be
edited afterwards. Two neighbors who had each picked "Through a coordinator" could both say yes and be left
with each other's name. Where there is one coordinator, or a busy one, that is where the help stops.

## What it does
Once both have said yes, the match page lets each of them share a phone number or an email with the other,
for that match alone. It shows what will be shared before it goes, and "Stop sharing" is there afterwards.

| On the match page | The asker | The helper |
|---|---|---|
| Both have said yes | a button for each way that isn't shown yet | the same |
| The helper hasn't been vouched for here | no button, and the page says what it waits for | has the button |
| A kind of help coordinators arrange (`coordinators_only_contact`) | no button | has the button |
| The post shares it already, or the email isn't confirmed | no button for that one | the same |
| Nothing on the account to share | a link to settings, unless a line above keeps it back anyway | a link to settings |
| The other person has left, was removed, or is in a linked community | no button | no button |
| They blocked the other person | no button | no button |
| They were blocked | the page and the answers anyone gets; it reaches nobody and no notice goes out | the same |
| Waiting for a yes, cancelled, or run out | no button | no button |
| Done, for two weeks | "Stop sharing" only | the same |
| Done longer ago than that | nothing: the page doesn't show how to reach anybody any more (key 682) | the same |

## Who sees it
- **The other person, on this match.** It is kept on the match and not on the ask or the offer, so the next
  helper never gets what was meant for this one.
- **Coordinators don't.** They read that a way to be reached was shared, and never what, so they know there is
  no message left to carry. What an ask or an offer shares is still open to them, as before. Protocol §8.2 names
  the widest circle contact may reach, and this stays inside it.
- **A block always wins**, whether it came before the share or after it.

## How it is kept
- `Match.asker_shares` and `Match.helper_shares` hold which kind (`phone`, `email`, or `any` for both), never
  the number itself. Null: never used. Empty: taken back.
- One rule decides what is shown and what can be shared: `Match.shown_of`. `apps/matches/sharing.py` asks it
  what would be new to the other person, and adds the cases the rule doesn't know (the match is open, the other
  person is still here, you haven't blocked them).
- `MatchShareView`, route `match-share`, POST only. It locks the match and asks the same rule again, because a
  page may have been open for a while.
- The other person gets one notice, the first time only. The number is never in it, because an email can't be
  taken back.
- The log keeps `match.shared` with the kind, and `match.share_stopped`.

## Limits, said on the page
Stopping takes it off the page. It can't take back what someone has already written down.

## Not in it
- No messages between neighbors.
- An ask or an offer still can't be edited.
- Across linked communities, what the ask shares crosses with the acceptance, and nothing later follows it.

## Going back a version
The two columns can stay. An older version of the app doesn't read them, so what was shared here isn't shown
until the newer version is back.

Tests: `tests/test_share_on_a_match.py`, `apps/federation/tests/test_no_sharing_across_a_link.py`.
