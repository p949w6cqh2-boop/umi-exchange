# Parish Pilot Playbook

*A 90-day guide to launching UMI Exchange in a parish. Wherever you see [Parish], `app.yourparish.example` or `YOURCODE`, put in your own.*
*Refreshed 2026-08-01 against the `main` branch. See `STATE.md` for the verified feature list.*

> **When can this start?** Not before the safety gate closes. Six hard preconditions are
> written down in `docs/ethics-and-safety.md`; **three are done** (on-behalf-of consent
> handled honestly, a written legal-response plan, backups proven by real restores) and
> **three remain** (monitoring that pages a person, key custody held by more than one
> person, governance beyond a solo steward). Until all six are checked, the board carries
> fictional demo content only, and no parishioner's need, situation or identity enters the
> system. That promise covers content, not accounts: sign-up is open on the reference
> instance and some real people have registered there (`docs/ethics-and-safety.md`, Part 4).
> This document is the plan for the day the gate opens.

---

## 1. Executive summary

> *"All the believers were one in heart and mind. No one claimed that any of
> their possessions was their own, but they shared everything they had… And
> there were no needy persons among them. For from time to time those who owned
> land or houses sold them, brought the money from the sales and put it at the
> apostles' feet, and it was distributed to anyone who had need."*
> — **Acts 4:32–37**

The earliest Church kept a simple, sacred practice: those who had something to
give were connected to those in need, and the community made sure **no one was
overlooked**. UMI Exchange is a quiet digital tool for doing exactly that, today,
inside one parish.

**What it is.** A private, parish-only board where members post **needs** ("I
need a ride to chemo on Thursdays") and **offers** ("I can fix small plumbing
problems"). A coordinator — or the members themselves — connect the two. Contact
details stay off the board entirely; when **both people agree to be matched** they
are shared between the two of them and their coordinator — a trusted person keeping
the introductions safe. It looks less like an app and more like a parish bulletin: warm,
calm, and uncluttered.

**Why a parish needs it.** Right now, requests for help travel by memory and
word of mouth — a note in the office, a mention after Mass, a name someone half
remembers. Things fall through the cracks. This gives the parish one trustworthy
place to see who needs help and who can give it, without anyone's phone number
ending up on a public list.

**What the pilot will achieve.** Over 90 days we will stand the tool up, train a
small coordinator team, quietly invite volunteers, then open it to the whole
parish — and measure whether it genuinely helps neighbors help neighbors. At the
end, Father and the team decide whether to keep it, grow it, or set it down.

---

## 2. Pilot timeline (90 days)

A steady, unhurried pace. Each phase is two weeks.

### Weeks 1–2 — Setup (technical)
- Provision a small server (VPS) or arrange hosting.
- Install Docker, run the hardening script, configure the environment.
- Deploy the app, run database setup, confirm the health check is green.
- Create the parish's community and the first **admin** (coordinator) account.
- *Outcome:* a working, secured site at the parish's web address.

### Weeks 3–4 — Onboard the coordinator team
- Gather 2–4 trusted people (staff or reliable volunteers) as coordinators.
- Walk them through the **coordinator workflows** (Section 5) using a few
  practice needs and offers.
- Print the **quick-start guide** (Section 4) and the parish **QR code**.
- Turn on **2FA** for coordinator accounts (built in; strongly recommended — Section 6).
- In **Settings → A problem with a coordinator**, name someone outside the site a neighbor can go to
  about a coordinator. Ask that person first. A report about a coordinator goes to the *other*
  coordinators, so while there is only one, this name is all a neighbor has.
- *Outcome:* a team that can post, match, and answer questions confidently.

### Weeks 5–6 — Soft launch (small group)
- Invite ~10–20 volunteers the coordinators already trust.
- Seed the board with a handful of real needs and offers so it isn't empty.
- Watch for confusion; fix wording, categories, anything awkward.
- *Outcome:* a small, friendly proof that the flow works end to end.

### Weeks 7–8 — Parish-wide announcement
- Run the **bulletin announcement** and **pulpit script** (Section 4).
- Display the QR code at exits and in the bulletin.
- Coordinators staff a table after Mass for one or two weekends to help people join.
- *Outcome:* the whole parish knows it exists and how to join.

### Weeks 9–10 — Monitor, support, iterate
- Coordinators check the **dashboard** a few times a week for stale needs.
- Follow up gently on needs that haven't been matched.
- Collect quick feedback ("Was this easy? Did it help?").
- *Outcome:* needs are actually getting met; rough edges smoothed.

### Weeks 11–12 — Evaluate and decide
- Pull the **success metrics** (Section 7).
- Hold a 30-minute review with Father and the coordinators.
- Decide: continue as-is, grow it, or pause. Plan any next steps (Section 8).
- *Outcome:* a clear, evidence-based decision.

---

## 3. Environment setup instructions (for the technical helper)

> This section is for whoever sets up the server. Everyone else can skip it.
> Commands assume a fresh Ubuntu VPS with Docker installed. Replace
> `app.yourparish.example` with the parish's actual domain (or server IP).

**1. Clone the repository**
```bash
git clone https://github.com/p949w6cqh2-boop/umi-exchange.git /opt/umi-exchange
cd /opt/umi-exchange
```

**2. Harden the server** (firewall, fail2ban, automatic security updates, SSH)
```bash
sudo bash scripts/harden.sh
```

**3. Create the environment file** `.env`
```bash
cp .env.example .env
```
Then edit `.env` and set at least these. The two `python3 -c …` lines print a
fresh secret — paste each result in:
```bash
# Required
SECRET_KEY=<paste output of: python3 -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())">
ENCRYPTION_KEY=<paste output of: python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())">
BLIND_INDEX_KEY=<paste output of: python3 -c "import secrets; print(secrets.token_urlsafe(32))">
ALLOWED_HOSTS=app.yourparish.example
SITE_URL=https://app.yourparish.example
DATABASE_URL=postgres://umi:${DB_PASSWORD}@db:5432/umi_exchange
DEBUG=False
DJANGO_SETTINGS_MODULE=config.settings.production

# Database password (used by the bundled Postgres container)
DB_PASSWORD=<choose a long random password>

# Optional but recommended
HEALTH_CHECK_TOKEN=<choose a random string>
SENTRY_DSN=            # leave blank unless you use Sentry
```
> The app **will refuse to start in production** if `SECRET_KEY` is the example
> value, `ENCRYPTION_KEY` is blank, or `BLIND_INDEX_KEY` is missing or reuses an
> encryption key — this is intentional, so a misconfigured server can't go live
> insecurely. `BLIND_INDEX_KEY` must be its own dedicated secret.

**4. Point the web server at your domain.** Edit `docker/Caddyfile.prod` and
replace the placeholder domain with `app.yourparish.example`. Caddy will fetch an
HTTPS certificate automatically.

**5. Start everything (production)**
```bash
docker compose -f docker/docker-compose.prod.yml up -d
```

**6. Run database migrations and create the first coordinator**
```bash
docker compose -f docker/docker-compose.prod.yml exec app python manage.py migrate
docker compose -f docker/docker-compose.prod.yml exec app python manage.py createsuperuser
```

**7. Collect static files** (the warm parish styling). The image does this at
build time; run it again any time the design changes:
```bash
docker compose -f docker/docker-compose.prod.yml exec app python manage.py collectstatic --noinput
```

**8. Verify the health endpoint** — should return `ok`:
```bash
curl https://app.yourparish.example/health/
# → {"status": "ok", "db": "ok", "cache": "ok"}
```

**9. Schedule a daily backup** (3 AM), locked, and give it somewhere **off the server** to go.
The copy holds everyone's names and addresses, so it is locked before it is saved, to a key that
stays with you. On **your own computer**, `age-keygen -o backup-key.txt` makes the key. That file
opens every copy: keep it off the server, print it, and put the paper somewhere safe. On the
server, with the `age1…` line it printed:
```bash
sudo apt-get install -y age && sudo mkdir -p /var/backups/umi
echo "age1…" | sudo tee /var/backups/umi/age-recipients.txt
```
Fill the `BACKUP_*` variables in `.env` (any S3-compatible bucket works) and set
`BACKUP_REQUIRE_REMOTE=1`, so a night the off-site copy fails is a loud error instead
of a silent local-only backup. Then:
```bash
echo "0 3 * * * cd /opt/umi-exchange && bash scripts/backup.sh" | crontab -
```
A backup is only real once you have restored from it — rehearse with `scripts/dr_sim.sh`, on
the computer that holds the key, before launch (`docs/deploy/vps-runbook.md` §9.1; we run the same
rehearsal on our own instance).

You're live. Log in at `https://app.yourparish.example/` with the coordinator account
and create the parish's community (this also generates the join code).

---

## 4. Onboarding materials (ready to copy)

### Bulletin announcement (one paragraph)
> **Help One Another — [Parish] Care Board.** Our parish now has a simple,
> private way to ask for a hand and to offer one. Need a ride to an appointment,
> a meal during illness, help with yard work, or a tutor for a child? Able to
> give a little time or a skill? Join the [Parish] Care Board, a members-only
> board where neighbors quietly connect. Your neighbor sees your contact details
> only after you both say yes. Coordinators can see them sooner, so they can
> help. Scan the code in this bulletin or ask a parish coordinator after Mass to
> get started. *"There were no needy persons among
> them."* (Acts 4:34)

### Pulpit script (≈30 seconds, after Mass)
> "Before you go — our parish has a new, simple way to care for one another.
> It's called the [Parish] Care Board. If you need help — a ride, a meal, a
> repair — or if you have a little time or a skill to share, you can join. Your
> neighbor sees your contact details only after you both say yes. Our coordinators
> can see them sooner, so they can help. There's a code in today's bulletin, and coordinators are at the doors to
> help you sign up. Let's make sure no one in our parish family is overlooked."

### QR code / join code
Each community has a unique join code and a matching QR image.
- **Placeholder join link:** `https://app.yourparish.example/join/?code=YOURCODE` —
  the real code is generated automatically when the community is created.
- **To get the real QR code:** a coordinator (admin) opens **Community Settings**
  and uses the join-code / QR option there. Print that QR image for the bulletin
  and the welcome table. If a code is ever shared too widely, a coordinator can
  **regenerate** it from the same page (the old one stops working).

### One-page quick-start guide for volunteers (plain English)

**Welcome to the [Parish] Care Board** 🌿
A private place to ask for help or offer it. Here's all you need to know.

**1. Join.** Point your phone camera at the parish QR code (or open the link from
the bulletin). You'll see a "Join" page. *On screen:* a single box asking for the
join code (already filled in) and your name. Tap **Join**.

**2. Look around.** You'll land on the **board** — a calm, cream-colored list of
cards. *On screen:* cards with a **green** edge are **needs** (someone asking for
help); cards with a **gold** edge are **offers** (someone able to help). Use the
search box or the category buttons at the top to filter.

**3. Offer help.** Tap **Post an Offer**, choose a category (e.g., "Transportation"),
write one line about what you can do, and tap post. *On screen:* a short form with
a few boxes; the green button at the bottom saves it.

**4. Ask for help.** Tap **Post a Need**, choose a category, describe what you
need, and pick how urgent it is. Your request appears as a green-edged card.

**5. Connect.** When you find a card you can help with (or that matches your need),
open it and tap **Propose Match**. The other person is notified. *On screen:* a
timeline shows the steps — Proposed → Accepted → Fulfilled.

**6. Share contact only when ready.** When someone proposes a match to you, you'll
see **Accept** and **Decline**. *On screen:* tapping Accept asks you once more, and
says what the other person will see. A phone or email opens only **after you have
both said yes**. Coordinators can see yours sooner, so someone trustworthy always
has eyes on the introductions. Reach out, arrange the help, done.

**7. Finish.** Once the help has happened, open the match and tap **Mark
Fulfilled**. That's it.

**Your privacy:** Nobody browsing the board ever sees your contact details, and no
other member sees them until you have both said yes. Your parish coordinators can see
them — that is on purpose, so a trusted person is watching out for scams and
strangers. You never have to post your home address — a general neighborhood is
enough. If you get stuck, ask a coordinator. Thank you for caring for our parish
family. 🙏

---

## 5. Coordinator workflows (step by step)

Coordinators can do everything a member can, **plus** post on behalf of others,
oversee all matches, and see the dashboard.

### A. Post a need on behalf of a family
Some people can't or won't use a phone/computer. A coordinator can post for them —
but the **consent belongs to the neighbor, never to the coordinator**.
1. Ask the person first, plainly: "May I put this on the parish board for you?"
   Their yes (spoken or written) is recorded as **their** consent — the coordinator
   signs only as the **witness** who heard it.
2. Tap **Post a Need**. Fill in the category, a short description, and urgency as
   usual.
3. In the **"On behalf of"** box, type the person's name (e.g., "the Romero
   family"). *This name is stored **encrypted**, and the board shows only
   **initials** until the person's own consent is on record.*
4. Post it. The need now appears on the board for others to help with. If the
   person changes their mind, a coordinator withdraws the consent and the name
   comes back down to initials.

### B. Propose a match
1. Open a **need** card (green edge) you can pair with an offer — or open an
   **offer** card.
2. Tap **Propose Match**. If you're matching a specific offer, select it.
3. The need's owner is notified. The match now shows as **Proposed**.

### C. Accept a match and reveal contact info
1. Open the match (from a notification or the board).
2. Review the two sides. Tap **Accept Match** → confirm in the pop-up.
3. Contact details for both people now appear in the green box, and the other
   party is notified. *(Every time contact info is shown, the system records it
   in the audit log — see Section 6.)*

### D. Mark a match fulfilled
1. Once the help has actually happened, open the match.
2. Tap **Mark Fulfilled**. You may add a short note (e.g., "ride completed").
3. The need closes. The timeline shows Proposed → Accepted → Fulfilled.

### E. End a match that shouldn't go ahead
While two people are still deciding, you can end a match for them: one set up by mistake, or one on a post
you have to take down.
1. Open the match and tap **End this match**, then **Yes, end it**.
2. Both of them get a notice that a coordinator ended it, and that they can ask why. So be ready to say.
3. The ask and the offer stay on the board. "Who did what" in **Community Settings** shows that you ended a
   match, and never whose.

Once both have said yes, ending it is theirs.

### F. Use the coordinator dashboard
Open **Community Settings → Dashboard** (coordinators/admins only).
- **Metrics:** open needs, active offers, pending matches, and fulfilled counts
  for the period (week/month/quarter/year).
- **Stale needs:** needs that have sat too long without a match — these are your
  follow-up list. Reach out or propose a match.
- **Export (CSV):** download a spreadsheet of needs or matches for record-keeping
  or a report to Father. *(The download buttons produce `needs` and `matches`
  CSV files.)*

---

## 6. Privacy briefing (plain language)

This tool is built to protect people. In plain terms:

- **Contact info is hidden until a match is accepted.** Browsing the board, you
  never see anyone's phone or email. Members see each other's **only** after both
  sides accept a match. **Coordinators can see members' contact details, match or
  no match** — deliberate oversight, the same reason a parish office keeps the
  directory, and every look is logged.
- **On-behalf-of consent belongs to the neighbor.** When a coordinator posts for
  someone, the record names that person as the one who consented — the coordinator
  is only the witness — and the board shows initials until that yes is real.
- **No street addresses.** The neighborhood field is for a **general area**
  ("Westside," "near the school"), not a house number. Encourage people to keep
  it general.
- **Every contact reveal is logged.** The system keeps a tamper-proof **audit
  log** of who viewed contact information and when. The log can be added to but
  **never edited or deleted** — even by an administrator.
- **Coordinators can see everything — so protect those accounts.** Coordinators
  can view all needs, offers, and matches. Because of that, **turn on two-factor
  authentication (2FA)** for every coordinator account. It is built in: once a
  coordinator enrolls an authenticator app, login **requires** the extra code
  (with printed recovery codes as backup).
- **The data stays under parish control.** The parish can **self-host** the tool
  on its own server (the data lives there and nowhere else), or we can host it on
  the parish's behalf. Either way it is **private to the parish** — there is no
  public directory, no selling of data, no ads.

---

## 7. Success metrics (measure at 90 days)

Keep it simple. Most numbers come straight from the dashboard and CSV export.

| Metric | How to get it | Why it matters |
|---|---|---|
| **Needs posted** | Dashboard / needs CSV | Are people comfortable asking? |
| **Offers posted** | Dashboard / offers count | Is there capacity to give? |
| **Matches fulfilled** | Dashboard / matches CSV (status = fulfilled) | The real outcome — help delivered |
| **Avg. time from need → match** | Compare each need's posted date to its match's accepted date (matches CSV) | How responsive is the community? |
| **Volunteer feedback** | A 3-question survey or after-Mass chats | Did it save time? Was it easy? Would they use it again? |

A simple target for a first pilot: **a steady trickle of fulfilled matches and
volunteers who say it was easy and would use it again.** Numbers matter less than
whether real needs were quietly met.

---

## 8. Post-pilot roadmap

If the pilot succeeds, here's what could come next — in rough order.

### Beyond Core (built, deliberately switched off for the pilot)
The tool now conforms to **UMI Protocol v0.1 at Core + Casework + Federation v1.**
Some of yesterday's "futures" are already real code:
- **Member tags & verification** — coordinators can tag and verify members (the
  trust layer under future vouching badges). Available from day one if wanted.
- **Federation** — parishes linking boards into a wider network. Built, **off by
  default**, and it stays off for the pilot: one parish, one board, kept simple.
- **Referrals** to partner ministries remain future work.

### Other "lakes" (companion tools from the wider vision)
- **Case Notes is built.** A private, structured way for the St. Vincent de Paul /
  care team to track ongoing situations — encrypted narratives, strict access
  rules, a 4-hour re-authentication window on sensitive views, the same
  append-only audit trail. It ships in the same software but is **not part of
  this 90-day pilot**: the aid board earns trust first. When the parish is ready,
  it is a switch to plan for, not a build to wait on.
- **Skills Directory** — a searchable, opt-in list of parishioners' skills and
  trades. Still future work.

The pilot stays deliberately small — the board, a coordinator team, the parish.

### Cost / tiers
For a single parish pilot, the **free, self-hosted tier is more than enough** — the
whole thing runs comfortably on a small ~$5–10/month server. There is no need to
pay for anything during the 90 days. A paid/hosted tier (we run and maintain it,
handle backups and updates) only becomes relevant if the parish would rather not
manage a server, or if multiple parishes join a shared network later.

---

*Father should be able to hand Sections 4–6 to a volunteer and say "follow this."
Section 3 is for the technical helper. Questions, or ready for the next lake?
Start a new chat and point it at `STATE.md` first.*
