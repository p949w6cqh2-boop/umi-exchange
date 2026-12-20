# A community can list itself in a public directory (opt-in) — design

**Status:** approved by the founder 2026-12-16 (his "416", on the short design offered that night). Small change.

## Why

Nobody can find a community. `apps/communities/urls.py` has creation and per-slug pages and no
list, browse or search; `Community.visibility` changes only whether a signed-out front page shows
(`apps/pages/models.py:25-30`). A community that wants to be found has no way to be. The roadmap
carried three shapes for his call: (a) `public` means listed, (b) opt-in only, a coordinator
checkbox, (c) no directory. **He picked (b).**

## Goals

- A coordinator or admin can choose to list their community. Off by default, for every community,
  existing and new.
- Anyone, signed in or not, can see the listed communities at `/communities/`: name and description.
- A listed community with a public front page links to it.

## Non-goals

- Joining stays code-only. No "request to join" button: that is a new inbound route from strangers
  and its own decision.
- No search, map, area, member count, or coordinator name in the listing.
- The three-way visibility picker is untouched (`public` and `unlisted` still behave the same).

## Anti-goals (a failure even if it works)

- The join code appearing anywhere in the directory.
- A community listed without someone in it choosing that.

## Approaches considered

- (a) Make `visibility=public` mean listed: no new field, but it changes what every existing public
  community discloses, silently. Rejected by his pick.
- **(b) A separate `listed` checkbox (picked):** an explicit, reversible, audited choice, independent of
  the front page.
- (c) No directory: leaves the gap. Rejected by his pick.

## Design

- `Community.listed = BooleanField(default=False)`, migration `communities 0009`.
- `CommunitySettingsForm` gains `listed` (the settings view already admits admins and coordinators
  only, `apps/communities/views.py:532-545`). The create form does not: listing is chosen after a
  board exists. Label: "List this community in the public directory". Help text says what shows (name
  and description) and that the code never does.
- The `community.updated` audit row records `listed` beside `visibility` (a flag, not free text).
- `/communities/` (name `community-directory`), no login: listed and active communities, by name.
  Each shows its name and its description (escaped, line breaks kept). If its front door is open
  (not private and at least one published landing page, the same rule as `pre_auth_visible`), it links
  to `pages:index`. Empty state: "No community has listed itself yet." A closing line: joining takes a
  code from the community itself.
- Links to the directory: the landing page's "The board is waiting." block and the join page's "I have
  a code" door ("No code? See communities that list themselves.").
- `docs/ethics-and-safety.md` records the disclosure: a listed community publishes its name and
  description; off by default; a coordinator's choice; audited.

## Left to the builder

Template markup and styling, following `templates/pages/` public pages.
