# A Category Can Require a Verified Tag: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A category can name one of its community's tags; only a member holding that tag with status `verified` can be the helper in that category.

**Architecture:** One nullable FK `Category.required_tag` (PROTECT), two small methods on `Category` (`helper_allowed`, `helper_refusal`), and a check at each door where a helper is decided: the offer form, match propose, match accept, the federated proposal. The need page shows the refusal line instead of propose buttons.

**Tech Stack:** Django 5, PostgreSQL 16 (test DB on 127.0.0.1:5433), pytest + factory_boy (`tests/conftest.py`).

**Spec:** `docs/superpowers/specs/2026-12-15-category-required-tag-design.md`

## Global Constraints

- Fail closed: no path may let a member without a `verified` MemberTag be the helper in a gated category.
- The category that decides is the **need's** category, not the offer's.
- The refusal copy, exactly: `Helping with {category.name} needs a verified {tag.label} tag. A coordinator can verify it.`
- No coordinator exemption as helper. Asking (posting a need) is never gated.
- Refusals from match views use the existing `_reject(request, slug, pk, message, 403)`.
- Product copy checks against the brain's `identity/voice.md`: plain words, no em-dashes in new copy.

## Review Focus

1. A tag revoked between propose and accept: accept must refuse (Task 3 test `test_accept_refuses_after_the_tag_is_revoked`).
2. An offer filed under an ungated category proposed to a gated need: refuse (Task 3 `test_an_offer_from_another_category_cannot_help_a_gated_need`).
3. A coordinator brokering a match for an untagged offer owner: refuse (Task 3 `test_a_coordinator_cannot_broker_an_untagged_helper`).
4. A `pending` or `self_claimed` tag must not count (Task 1 `test_helper_allowed_needs_a_verified_tag`).
5. Deleting the required tag must not silently ungate (Task 1 `test_a_required_tag_cannot_be_deleted`).

---

### Task 1: The field, the check, the migration

**Files:**
- Modify: `apps/communities/models.py` (class `Category`, ~line 212)
- Create: `apps/communities/migrations/0008_category_required_tag.py` (via `makemigrations communities`)
- Test: `tests/test_category_required_tag.py` (new)

**Interfaces:**
- Produces: `Category.required_tag` (FK `tags.Tag`, `null=True, blank=True, on_delete=PROTECT, related_name="required_by_categories"`);
  `Category.helper_allowed(member) -> bool`; `Category.helper_refusal() -> str` (the Global Constraints copy; only meaningful when `required_tag` is set);
  `Category.clean()` raises `ValidationError({"required_tag": ...})` when `required_tag.community_id != self.community_id`.

- [ ] **Step 1: Write the failing tests** in `tests/test_category_required_tag.py`, with a fixture `w` (community, gated category "Childcare" whose `required_tag` is a new `Tag(slug="safe-environment", label="Safe Environment", tier="coordinator_verified")`, an ungated category, members `asker`, `helper`, `coord` (role coordinator)) and a helper `_tag(member, tag, status)` that creates a `MemberTag`:
  - `test_helper_allowed_without_a_required_tag`: ungated category → `helper_allowed(helper) is True`.
  - `test_helper_allowed_needs_a_verified_tag`: for status in `self_claimed`, `pending`, `rejected`, `revoked`, `removed` → False; `verified` → True.
  - `test_another_members_verified_tag_does_not_count`.
  - `test_helper_refusal_names_the_category_and_the_tag`: equals `"Helping with Childcare needs a verified Safe Environment tag. A coordinator can verify it."`
  - `test_a_tag_from_another_community_is_refused`: `full_clean()` raises `ValidationError` with key `required_tag`.
  - `test_a_required_tag_cannot_be_deleted`: `tag.delete()` raises `ProtectedError`.
- [ ] **Step 2: Run, expect FAIL** (`AttributeError`/`TypeError` on `required_tag`): `.venv/bin/pytest tests/test_category_required_tag.py -q`
- [ ] **Step 3: Implement** the field and three methods; `helper_allowed` queries `MemberTag.objects.filter(member=member, tag_id=self.required_tag_id, status="verified").exists()` with a local import (avoids the communities↔tags cycle). Run `makemigrations communities`.
- [ ] **Step 4: Run, expect PASS**; also `makemigrations --check --dry-run` prints `No changes detected`.
- [ ] **Step 5: Commit** (`feat(categories): a category can require a verified tag`).

### Task 2: The offer form

**Files:**
- Modify: `apps/offers/forms.py` (`OfferForm`, add `clean()`)
- Test: `tests/test_category_required_tag.py`

**Interfaces:** Consumes `helper_allowed`, `helper_refusal` (Task 1). `OfferForm` already holds `self.member` (`apps/offers/forms.py:57`).

- [ ] **Step 1: Failing tests** (POST to `reverse("offer-create", args=[slug])` with `category`, `title`, `description`, `contact_pref="in_app"`):
  - `test_an_untagged_member_cannot_offer_in_a_gated_category`: response 200, the refusal copy in the page, `Offer` count unchanged.
  - `test_a_verified_member_can_offer_in_a_gated_category`: 302, one offer.
  - `test_offering_in_an_ungated_category_is_unchanged`: untagged member, ungated category → 302.
- [ ] **Step 2: Run, expect FAIL** (the untagged offer is created).
- [ ] **Step 3: Implement** `OfferForm.clean()`: when the cleaned category refuses `self.member`, `add_error("category", category.helper_refusal())`. The category input is hidden, so make sure the form template shows category errors (`templates/offers/create.html`): non-field or category errors must be visible.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** (`feat(offers): only a tagged member offers in a gated category`).

### Task 3: Propose and accept

**Files:**
- Modify: `apps/matches/views.py` (`MatchProposeView.post` after the self-match guards, ~line 76; `MatchUpdateView.post` in the accept guards, ~line 370)
- Test: `tests/test_category_required_tag.py`

**Interfaces:** Consumes Task 1. Helper member = `offer.offerer` when the match has an offer, else the proposer (`member` at propose, `match.proposed_by` at accept). Category = `need.category`.

- [ ] **Step 1: Failing tests**, all on a need in the gated category posted by `asker`:
  - `test_an_untagged_volunteer_cannot_propose`: `helper` posts `need_id` only → 403, body contains the refusal, no `Match`.
  - `test_a_verified_volunteer_can_propose`: → 302, one `Match`.
  - `test_a_coordinator_cannot_broker_an_untagged_helper`: `coord` posts with `helper`'s offer (gated category) → 403, no `Match`.
  - `test_an_offer_from_another_category_cannot_help_a_gated_need`: `helper`'s offer in the ungated category → 403.
  - `test_accept_refuses_after_the_tag_is_revoked`: verified helper proposes, then the MemberTag is set to `revoked`, `asker` posts `status=accepted` to `match-update` → 403, match still `proposed`, need still `open`.
  - `test_asking_in_a_gated_category_is_open_to_anyone`: `asker` (untagged) posts a need via `need-create` → 302.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** both guards with `_reject(request, slug, …, need.category.helper_refusal(), 403)`; at accept, only when `new_status == "accepted"`.
- [ ] **Step 4: Run, expect PASS**; then `tests/test_ask_this_neighbor.py tests/test_both_yeses.py` still pass.
- [ ] **Step 5: Commit** (`feat(matches): a gated category's helper must hold the tag, at propose and at accept`).

### Task 4: The need page says why

**Files:**
- Modify: `apps/needs/views.py` (`NeedDetailView.get_context_data`, ~line 87): add `ctx["helper_refusal"]` = the refusal when the viewer is not the poster and `need.category.helper_allowed(member)` is False, else `""`.
- Modify: `templates/needs/detail.html` (~line 70-105): when `helper_refusal`, show it as one `<p>` in place of the "Your offers that could help" list.
- Test: `tests/test_category_required_tag.py`

- [ ] **Step 1: Failing tests**: `test_the_need_page_tells_an_untagged_helper_why` (GET as `helper` with an offer in the gated category: the refusal copy present, `Propose Match` absent); `test_the_need_page_is_unchanged_for_a_verified_helper` (`Propose Match` present); `test_the_poster_sees_no_refusal` (GET as `asker`: copy absent).
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** (`feat(needs): a gated ask says what it takes to help`).

### Task 5: Federation stays shut

**Files:**
- Modify: `apps/federation/matching.py` (`receive_proposal`, inside the atomic block after the `gone` check, ~line 103): `if need.category.required_tag_id: return {"status": "rejected", "reason": "tag_required"}`.
- Test: `apps/federation/tests/test_category_required_tag.py` (new; reuses `_shared_need` from `apps.federation.tests.test_containment` and the `fed_settings`, `active_link`, `world` fixtures).

- [ ] **Step 1: Failing test** `test_receive_proposal_refuses_a_gated_need`: gate the shared need's category, call `matching.receive_proposal(...)` as in `test_receive_proposal_refuses_a_hidden_need` → `status == "rejected"`, `reason == "tag_required"`, no authority `FederatedMatch`.
- [ ] **Step 2: Run, expect FAIL.**  **Step 3: Implement.**  **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** (`feat(federation): a gated category takes no federated helper`).

### Task 6: CHANGELOG, gate, PR

- [ ] **Step 1:** `CHANGELOG.md`, one plain bullet under Unreleased: a category can require a verified tag; only members whose tag a coordinator verified can offer or help in it; anyone can still ask.
- [ ] **Step 2:** `/gate` (ruff, format, migrations check, FULL suite on Postgres read from a file, bandit/semgrep, `check --deploy`). Green = `N passed`, no `failed`, no `error`.
- [ ] **Step 3:** Commit, push the branch alone, open the PR (body: what, why, the four doors, tests, gate line), `/ci-watch`. **Stop at merge: his key. Deploy is a separate key.**
