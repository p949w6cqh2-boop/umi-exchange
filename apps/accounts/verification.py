"""Human verification (docs/specs/human-verification.md, keyed A+C build 2026-08-12).

One helper module, three jobs:

* the signed email-verification token (48h, `django.core.signing`);
* the register-form bot checks (honeypot field + minimum form age) — both trip paths
  return the SAME response shape as success, so a bot author gets no oracle;
* ``VerifiedRequiredMixin`` — the soft gate. An unverified account can sign in and look
  around; the doors it cannot pass are community join, posting a need or an offer,
  proposing a match, and publishing a community page (2026-10 bug hunt, L11: a published
  landing page is what anonymous visitors see). Two exits, both plain-worded on the
  pending page: click the email link, or a coordinator vouches in person (a robot doesn't
  sit in a pew).
"""

import hashlib
import logging
import re
import smtplib
import time
from urllib.parse import parse_qs, urlsplit

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.cache import cache
from django.core.mail import send_mail
from django.shortcuts import redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.crypto import salted_hmac

logger = logging.getLogger(__name__)


def _sent(send, *args, **kwargs):
    """Run a send. False, and a line in the log, when the mail server would not have it."""
    try:
        send(*args, **kwargs)
    except (smtplib.SMTPException, OSError) as error:
        # What kind of failure, not its words: a mail server's answer repeats the address it refused.
        name, kind = getattr(send, "__name__", "send"), type(error).__name__
        logger.error("mail delivery failed in %s: %s %s", name, kind, getattr(error, "smtp_code", ""))
        return False
    return True


def letter_went(send, *args):
    """Run a send and say whether the letter went out, so the page can say so too.

    Only for a letter that goes to the same address whatever the answer is, like the one after
    signing up: a free address gets its link and a taken one a note to its owner. Where only some
    answers send, this would tell them apart. Those stay with mail_quietly."""
    return _sent(send, *args)


def mail_quietly(send, *args, **kwargs):
    """Run a send; log a delivery failure instead of raising it, and tell the caller nothing.

    Whether mail went out must never decide the response. These views send on only SOME
    branches (a free address gets a link, a taken one does not; a known address gets its
    usernames, an unknown one gets nothing), so an SMTP failure that turns into a 500 says
    which branch ran, and that is exactly the registered-or-not answer the pages refuse to
    give (2026-10 bug hunt). Django's own PasswordResetForm swallows the same way."""
    _sent(send, *args, **kwargs)


EMAIL_VERIFY_SALT = "accounts.email-verify"
HONEYPOT_TS_SALT = "accounts.register-ts"
EMAIL_TOKEN_MAX_AGE = 48 * 3600  # the spec's 48 hours
MIN_FORM_SECONDS = 3  # a human reads the form; a script does not
# A stamp lasts a day (a tab left open overnight still works) and works once (2026-10 bug hunt,
# L52): it had no age limit, so one stamp, rendered once, signed up any number of accounts forever.
HONEYPOT_TS_MAX_AGE = 24 * 3600


# ── email verification token ─────────────────────────────────────────────


def make_email_token(user):
    # The address rides in the token (2026-09-26, #172): a click proves control of the
    # address the link was SENT to, which is not necessarily the one on the account by
    # the time it is clicked. Confirming the current address from a link sent to an old
    # one would bless an inbox nobody proved.
    return signing.dumps({"uid": str(user.pk), "email": user.email or ""}, salt=EMAIL_VERIFY_SALT)


def read_email_token_claims(token):
    """{"uid", "email"} from a valid, unexpired token; None otherwise (no exceptions out).

    "email" is None for a LEGACY token (issued before 2026-09-26, uid only). Four went out
    that day; they stay valid for their 48 hours and confirm the account's current address.
    The residual is bounded and named: an admin changing that address inside the same 48h.
    """
    try:
        data = signing.loads(token, salt=EMAIL_VERIFY_SALT, max_age=EMAIL_TOKEN_MAX_AGE)
    except signing.BadSignature:  # SignatureExpired subclasses BadSignature
        return None
    if not data.get("uid"):
        return None
    return {"uid": data["uid"], "email": data["email"] if "email" in data else None}


def read_email_token(token):
    """User pk from a valid, unexpired token; None otherwise (no exceptions out)."""
    claims = read_email_token_claims(token)
    return claims["uid"] if claims else None


# ── add-an-email-later token (docs/specs/account-recovery.md §A) ─────────────
#
# A SEPARATE SALT, and that is the security property, not tidiness. The register
# token above carries only a uid. Sharing a salt would let any old registration
# link be replayed against the confirm route to attach an address of the
# attacker's choosing to that account — the token would say "this uid is
# genuine", and the address would be whatever the URL claimed.
#
# The pending address rides INSIDE the signed payload rather than in a database
# column. User.email is unique=True, so an unconfirmed write would let anyone
# squat an address they do not control, and squatting also denies that address
# to its real owner permanently. Nothing is written until the link is clicked.
EMAIL_ADD_SALT = "accounts.email-add"


def email_state(user):
    """A fingerprint of the account's email as it stands now.

    An add-email link carries the fingerprint from when it was sent and is refused once the
    account's email has changed since, so confirming any address retires every older link,
    the one just used included. Without it, a link to a mistyped inbox opened later replaced
    the address confirmed after it, and a used link could revert a later change for 48 hours
    (2026-10 bug hunt). The same idea as PasswordResetTokenGenerator's hash of the password."""
    confirmed = user.email_confirmed_at.isoformat() if user.email_confirmed_at else ""
    return salted_hmac(f"{EMAIL_ADD_SALT}.state", f"{user.pk}|{user.email or ''}|{confirmed}").hexdigest()[:32]


def make_add_email_token(user, email):
    return signing.dumps({"uid": str(user.pk), "email": email, "st": email_state(user)}, salt=EMAIL_ADD_SALT)


def read_add_email_token(token):
    """(uid, email, state) from a valid, unexpired token; (None, None, None) otherwise.

    state is None for a link sent before links carried one; those expire within 48 hours on
    their own, so accepting them costs at most one window after the deploy."""
    try:
        data = signing.loads(token, salt=EMAIL_ADD_SALT, max_age=EMAIL_TOKEN_MAX_AGE)
    except signing.BadSignature:  # SignatureExpired subclasses BadSignature
        return None, None, None
    return data.get("uid"), data.get("email"), data.get("st")


def send_add_email_verification(request, user, email):
    """Sent to the NEW address, never to user.email — the whole point is that
    the account may not have one yet."""
    token = make_add_email_token(user, email)
    body = render_to_string(
        "emails/verify_email.txt",
        {
            "username": user.username,
            "link": request.build_absolute_uri(f"/auth/email/confirm/{token}/"),
        },
    )
    send_mail("Confirm your email for the Reciprocal Aid Network", body, None, [email], fail_silently=False)


def send_email_changed_notice(user, old_address, new_address):
    """To the proven address an email change replaced (2026-10 bug hunt, L48). Without it a change
    made by someone else finished in silence, and every later reset went to them."""
    body = render_to_string("emails/email_changed.txt", {"username": user.username, "new_address": new_address})
    send_mail("Your email was changed on the Reciprocal Aid Network", body, None, [old_address], fail_silently=False)


# ── registration (docs/specs/email-confirmation.md "Registration", option C; #171) ──
#
# Registration no longer writes the address. It used to, unproven, and User.email is
# unique=True, so anyone could register with YOUR address and deny it to you for good.
# It also used to refuse a taken address with "This email is already in use", which told
# any stranger whether an address had an account here: the one question password reset
# and username recovery both refuse to answer. Now the address rides in the add-email link
# (#169's route writes it, with its proof, on the click), and the person registering sees
# the same page whether or not the address is taken.
#
# The address waits in the SESSION, never on the user row, so the waiting page can say
# where the link went and the resend button can reach it.
PENDING_EMAIL_KEY = "pending_email"
# The address whose link would not go out, kept until one does, so the pages stop saying "we sent".
# The address and not a yes or no: one on the account and one still waiting each have a link.
EMAIL_DID_NOT_GO_KEY = "email_did_not_go"

# A join link's code (the parish flyer's QR), kept in the SESSION while its holder signs in,
# signs up and confirms their email, so the join page can offer it again and the confirmation
# link can bring them back to it (JoinCommunityView, ConfirmAddEmailView). Only the code is
# kept, never a URL: nothing redirects anywhere a visitor typed.
PENDING_JOIN_CODE_KEY = "pending_join_code"
# What a join code can look like (generate_join_code makes 8 of these; the field allows 12).
JOIN_CODE_SHAPE = re.compile(r"[A-Z0-9]{1,12}")


def keep_join_code(request, typed):
    """Keep a well-formed join code for the join page to offer. True if this was one. Says nothing
    about whether any community has it: only the join form answers that, to someone signed in."""
    code = typed.strip().upper()
    if not JOIN_CODE_SHAPE.fullmatch(code):
        return False
    request.session[PENDING_JOIN_CODE_KEY] = code
    return True


def join_code_in(address):
    """The code in a join link, or "" when the address is anything else."""
    parts = urlsplit(address)
    if parts.path != reverse("community-join"):
        return ""
    return parse_qs(parts.query).get("code", [""])[0]


def send_registration_email(request, user, email):
    """The confirm link, or, when the address already belongs to another account, a notice
    to its owner instead. A link there would only be refused at confirm time; the notice
    points at the sign-in they probably forgot. It names no account."""
    taken = get_user_model().objects.filter(email__iexact=email).exclude(pk=user.pk).exists()
    if not taken:
        send_add_email_verification(request, user, email)
        return
    body = render_to_string(
        "emails/already_registered.txt",
        {
            "login_link": request.build_absolute_uri(reverse("login")),
            "username_link": request.build_absolute_uri(reverse("username_recovery")),
            "reset_link": request.build_absolute_uri(reverse("password_reset")),
        },
    )
    send_mail("About your Reciprocal Aid Network account", body, None, [email], fail_silently=False)


def send_verification_email(request, user):
    """One verification message. Delivery inherits the email runbook's backend —
    console in dev, SMTP in production once the steward's creds land.

    The ONE sender allowed to address `user.email` directly rather than
    `user.deliverable_email`: a confirmation link has to go to the unproven address,
    because proving it is the whole point. tests/test_email_confirmation.py allowlists
    exactly this function by name; any other raw recipient fails the build."""
    token = make_email_token(user)
    body = render_to_string(
        "emails/verify_email.txt",
        {
            "username": user.username,
            "link": request.build_absolute_uri(f"/auth/verify/{token}/"),
        },
    )
    send_mail("Confirm your email for the Reciprocal Aid Network", body, None, [user.email], fail_silently=False)


# ── register-form bot checks (option C) ──────────────────────────────────


def honeypot_timestamp():
    """Signed render-time stamp for the register form."""
    return signing.dumps(time.time(), salt=HONEYPOT_TS_SALT)


def register_post_trips(request):
    """True when the POST looks scripted: honeypot filled, timestamp missing, forged,
    older than a day or already used, or the form came back faster than a human can
    read it. Callers must respond with the same shape as success (no oracle)."""
    if request.POST.get("website", "").strip():
        return True
    stamp = request.POST.get("hp_ts", "")
    try:
        rendered_at = signing.loads(stamp, salt=HONEYPOT_TS_SALT, max_age=HONEYPOT_TS_MAX_AGE)
    except signing.BadSignature:  # SignatureExpired is one
        return True
    if (time.time() - float(rendered_at)) < MIN_FORM_SECONDS:
        return True
    return not _first_use_of(stamp)


def _first_use_of(stamp):
    """True the first time a stamp is seen. A cache failure lets the sign-up through: the bot
    check is a speed bump, and one that fails closed shuts the door on people."""
    key = "hp_ts:" + hashlib.sha256(stamp.encode()).hexdigest()[:32]
    try:
        return cache.add(key, 1, timeout=HONEYPOT_TS_MAX_AGE + 60)
    except Exception:  # noqa: BLE001 - fail open, as the geo gate does
        logger.warning("register stamp: the cache is unavailable; the once-only check was skipped")
        return True


# ── the soft gate (option A) ─────────────────────────────────────────────


class VerifiedRequiredMixin:
    """Place AFTER LoginRequiredMixin. Redirects unverified accounts to the
    pending page that names both exits. Everything read-only stays open —
    this mixin belongs only on the write doors listed in the module docstring."""

    def dispatch(self, request, *args, **kwargs):
        user = request.user
        if user.is_authenticated and not user.is_human_verified:
            messages.info(
                request,
                "One more step before you can post: confirm your email, or ask a coordinator to vouch for you.",
            )
            return redirect("verify-pending")
        return super().dispatch(request, *args, **kwargs)
