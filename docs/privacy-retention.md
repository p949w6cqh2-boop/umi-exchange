# Privacy & Retention Policy — internal source of truth

> STATUS: policy set by Jasiah 2026-07-11 ("retention yes" on the proposed defaults).
> Public plain-language version: `/privacy/` (`templates/pages/privacy.html`).
> Rule for both documents: **a promise only belongs here if code enforces it.**

## The schedule (all BUILT unless tagged)

| Data | Kept | Then | Enforced by |
|---|---|---|---|
| Erasure request (§5.8) | — | within 30 days: account closed; name, email, phone, ZIP, posts and match notes emptied; the case record the steward names, and its closed cases, crypto-shredded | `manage.py erase_account --user <uuid>` (shows who and the plan; `--confirm` erases, and needs `--person <uuid>` or `--no-case-record`, because a case record is not joined to an account and the steward has to look). BUILT 2026-12-23. Running it within 30 days is operational: a steward does it by hand. What it does not reach: the docstring of `apps/accounts/erasure.py` |
| `Need.on_behalf_of` on terminal needs (fulfilled/closed/expired) | 12 months | crypto-shred, both columns | `apps.needs.tasks.shred_aged_need_pii`, DAILY |
| Casework narrative on closed cases (summary, emergency justification, notes, follow-ups, handoffs) | 7 years from `closed_at` | crypto-shred, both columns; consent revocation freezes the case immediately (built, §3.9) | `apps.casework.tasks.shred_aged_cases`, DAILY |
| Federation contact payloads | fulfilled + 72 h | crypto-shred both sides | federation retention sweep (built, Stage C) |
| Local match contact | not stored | reveal renders live from the member's own profile; nothing separate to shred | by construction |
| Backups | 30 days (`RETENTION_DAYS`, `scripts/backup.sh`) | aged out locally + B2 lifecycle rule; after age-out a shred is absolute | backup.sh + B2 bucket rule |
| Server logs: the web server's list of visits, the site's own errors, and what the database refused | up to a set size (the database's has no limit yet) | the oldest lines drop off. No visitor's address, browser, email, search words or private link is written down | the `no_visitors` rules in `docker/Caddyfile.prod`; `config/logs.py` on every handler in `config/settings/production.py`; `apps/audit/database_log.py`, which every `migrate` runs; the size limits in `docker/docker-compose.prod.yml` and the rotating files. Checked by `tests/test_the_server_log_names_nobody.py` |
| Audit log | kept indefinitely | PII-free by design; IPs stored as salted hashes only | `apps.audit` emit discipline + append-only REVOKE |

## Notes

- **Both envelope columns are nulled** (ciphertext AND DEK), not the DEK alone:
  Stage E getters fail loud on ciphertext-without-DEK, and the envelope censuses
  (`casework_envelope_status`, `migrate_on_behalf_envelope --verify`) count that
  state as unreadable/error. Nulling both keeps reads returning `None` and the
  censuses clean. The privacy effect is identical (content unrecoverable).
- **Bulk `.update()` in the casework shred is deliberate** — finalized notes
  refuse `save()` edits by design; a policy shred is not an edit. One audit row
  per case with PII-free counts.
- Free-text titles/descriptions of needs and offers are member-authored,
  community-visible content and are **not** in the shred schedule; they fall
  under account erasure instead. (DESIGNED: revisit if a pilot shows titles
  carrying third-party PII.)
- The public page and this doc must change together; the mission-page tests pin
  the public copy's key claims.
