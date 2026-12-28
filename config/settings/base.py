"""
UMI Exchange — Base Settings
Shared across all environments. Environment-specific overrides in development.py / production.py.
"""

import os
import stat
from pathlib import Path

import environ
from csp.constants import NONCE
from django.core.exceptions import ImproperlyConfigured

env = environ.Env()
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Read .env file if it exists (won't crash if missing)
env_file = BASE_DIR / ".env"
if env_file.exists():
    environ.Env.read_env(str(env_file))

# Key material arrives as a FILE, never as container environment. Docker writes a
# container's resolved environment into its own on-disk config and keeps it there
# for the container's LIFETIME, so every key named in compose's `environment:`
# block sat in plaintext on the droplet disk under root — exactly what
# ethics-gate box 3 says must end. The rig writes this file onto a tmpfs mount and
# the container config then records only the PATH.
#
# Only these names are honoured. The file is NOT a general env file: read_env()
# would let anything that could write it set DATABASE_URL or
# DJANGO_SETTINGS_MODULE too, which turns key disclosure into config injection.
# An allowlist keeps the blast radius exactly the keys. FEDERATION_PRIVATE_KEY is
# one of them (2026-12-06): the instance's federation identity is a key like the
# others, and without it here production had no safe place to keep it, since the
# droplet's .env would put it on disk and in each container's config.
SECRET_FILE_NAMES = frozenset(
    {"SECRET_KEY", "ENCRYPTION_KEY", "ENCRYPTION_KEYS", "BLIND_INDEX_KEY", "FEDERATION_PRIVATE_KEY"}
)


def _load_secrets_file(path_str):
    """Merge an allowlisted key file over the environment, or refuse loudly.

    Set-but-unusable is REFUSED rather than skipped, because that is the
    dangerous state: it looks configured and supplies nothing.

    The file wins over an existing variable on purpose — the droplet's .env may
    still carry a superseded key, and a rotation that silently kept the old one
    would be worse than a failure.
    """
    path = Path(path_str)

    # Checked before opening, and with lstat, so a symlink planted at the path is
    # refused rather than followed. A bind mount whose source is missing also makes
    # Docker create a DIRECTORY there, which lands here as "not a regular file".
    try:
        info = path.lstat()
    except OSError as exc:
        raise ImproperlyConfigured(
            f"UMI_SECRETS_FILE points at {path_str!r}, which cannot be read ({exc.strerror}). "
            "The key file lives on tmpfs and a reboot clears it — re-run "
            "`scripts/deploy-with-keys.sh deploy` from the steward's laptop."
        ) from exc

    if stat.S_ISLNK(info.st_mode):
        raise ImproperlyConfigured(
            f"UMI_SECRETS_FILE points at {path_str!r}, which is a SYMLINK. Refusing to "
            "follow it: the key file is written by the deploy rig and nothing else."
        )
    if not stat.S_ISREG(info.st_mode):
        raise ImproperlyConfigured(f"UMI_SECRETS_FILE points at {path_str!r}, which is not a regular file.")
    if stat.S_IMODE(info.st_mode) & 0o077:
        raise ImproperlyConfigured(
            f"UMI_SECRETS_FILE {path_str!r} is mode {stat.S_IMODE(info.st_mode):04o}: readable "
            "beyond its owner. A key file must be 0600 or stricter. Refusing to start."
        )

    loaded = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name = name.strip().removeprefix("export ").strip()
        if name not in SECRET_FILE_NAMES:
            # Silently ignored, never honoured. Named in the error below if nothing
            # at all was usable, so a typo is diagnosable without echoing values.
            continue
        os.environ[name] = value.strip().strip("'\"")
        loaded.append(name)

    if not loaded:
        raise ImproperlyConfigured(
            f"UMI_SECRETS_FILE {path_str!r} set none of {sorted(SECRET_FILE_NAMES)}. "
            "An empty or malformed key file is a failed deploy, not a default."
        )


secrets_file = env("UMI_SECRETS_FILE", default="")
if secrets_file:
    _load_secrets_file(secrets_file)

SECRET_KEY = env("SECRET_KEY", default="dev-only-insecure-key-change-in-production-please")
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
SITE_URL = env("SITE_URL", default="http://localhost:8000")
ENCRYPTION_KEY = env("ENCRYPTION_KEY", default="")
# Rotation-ready key list (primary first), comma-separated in the env. Preferred
# over the single ENCRYPTION_KEY; required to run rotate_keks / retire an old KEK
# (set ENCRYPTION_KEYS="<new>,<old>", rotate, then drop to "<new>"). crypto._keks()
# uses this list when present, falling back to ENCRYPTION_KEY otherwise.
ENCRYPTION_KEYS = env.list("ENCRYPTION_KEYS", default=[])
# §12.3 name blind index: DEDICATED HMAC key, deliberately SEPARATE from the
# encryption KEKs (a shared key would let an encryption-key holder test name
# equality, and vice versa). crypto.name_blind_index() fails closed when unset
# and refuses a value that matches any configured encryption key.
BLIND_INDEX_KEY = env("BLIND_INDEX_KEY", default="")
UMI_CONFORMANCE_LEVEL = env("UMI_CONFORMANCE_LEVEL", default="core")
DEBUG = env.bool("DEBUG", default=False)
# Runtime app DB role the append-only REVOKE targets (audit migration 0002 +
# restrict_audit_permissions). Set when migrations run as a separate owner
# role — revoking from the owner itself is a no-op it can undo. Empty = fall
# back to the connection's USER (single-role setups keep today's behavior).
AUDIT_DB_APP_ROLE = env("AUDIT_DB_APP_ROLE", default="")

# The ethics bright line (docs/ethics-and-safety.md Part 4). `manage.py bright_line` fails on any
# row in the people, households, casework or federation apps until this instance's own gate
# (Part 3) is met. Set True only once it is: the check then reports those rows instead of failing.
# Default False, so no instance inherits an open line by upgrading.
BRIGHT_LINE_OPEN = env.bool("BRIGHT_LINE_OPEN", default=False)

# ── Federation (Stage A — docs/federation-design.md; default OFF at every level) ──
FEDERATION_ENABLED = env.bool("FEDERATION_ENABLED", default=False)
FEDERATION_PRIVATE_KEY = env("FEDERATION_PRIVATE_KEY", default="")  # Ed25519 private JWK (manage.py federation_keygen)
FEDERATION_LOCALITY = env("FEDERATION_LOCALITY", default="")  # coarse label only — never an address
# §12 capabilities: withdrawing one from the doc is a per-feature rollback
# (peers stop asking). Stage D ships attestation on by default.
FEDERATION_CAPABILITIES = env.list("FEDERATION_CAPABILITIES", default=["discovery", "match", "attestation"])


# ── Apps ──────────────────────────────────────────────
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party (required)
    "django_htmx",
    "csp",
    # Project apps
    "apps.accounts",
    "apps.households",
    "apps.communities",
    "apps.needs",
    "apps.offers",
    "apps.matches",
    "apps.notifications",
    "apps.dashboard",
    "apps.audit",
    "apps.consent",
    "apps.people",
    "apps.casework",
    "apps.tags",
    "apps.health",
    "apps.federation",
    "apps.hub",
    "apps.moderation",
    "apps.pages",
    "apps.holds",
]

# Optional: Django-Q2 (for background tasks — not required for basic operation)
try:
    import django_q  # noqa: F401

    INSTALLED_APPS.append("django_q")
except ImportError:
    pass

# Optional: 2FA (django-two-factor-auth)
ENABLE_2FA = False
try:
    import django_otp  # noqa: F401
    import two_factor  # noqa: F401

    INSTALLED_APPS += [
        "django_otp",
        "django_otp.plugins.otp_totp",
        "django_otp.plugins.otp_static",
        "two_factor",
    ]
    ENABLE_2FA = True
except ImportError:
    pass  # 2FA not installed; features disabled gracefully

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # CSP header emitter — right after SecurityMiddleware (django-csp docs) so it
    # runs early enough to set the header/nonce on every response.
    "csp.middleware.CSPMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "apps.common.odd_input.NoEmptyByteMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.ratelimit.AuthRateLimitMiddleware",
    # After the rate limiter on purpose: a refused region still counts against the per-IP
    # throttle. Inert unless a GEO_* switch below is on (docs/specs/geolocking.md).
    "apps.accounts.geo.GeoGateMiddleware",
    "apps.casework.middleware.SensitiveSessionMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    # Last: it needs request.htmx and the messages store set up by the two above.
    "apps.accounts.idle.IdleTimeoutMiddleware",
]

# Optional: OTP middleware for 2FA (must come after AuthenticationMiddleware)
if ENABLE_2FA:
    MIDDLEWARE.insert(
        MIDDLEWARE.index("django.contrib.auth.middleware.AuthenticationMiddleware") + 1,
        "django_otp.middleware.OTPMiddleware",
    )

# ── Content Security Policy (django-csp 4.x — dict-only config) ──────────────
# Defined at base level so it is ENFORCED and TESTED in every environment: a
# prod-only policy is exactly what silently no-op'd before (untested until prod,
# and it never emitted at all).
#
# script-src, stage 1 of tightening it (option 303, 2026-12-12): 'unsafe-inline'
# is gone. Each response gets its own nonce (django-csp adds it to the header only
# when a page reads request.csp_nonce), every inline <script> carries it, and the
# inline handlers and javascript: links became data- attributes that
# static/js/actions.js answers. An injected <script> or onclick= no longer runs.
# tests/test_csp_script_nonces.py holds that line: every inline script nonce'd,
# no template with an inline handler.
# Stage 2 (option 303, 2026-12-14): 'unsafe-eval' is gone too. The standard
# Alpine build compiled every x-* expression with the Function constructor, so
# injected HTML carrying Alpine directives would run. Alpine's CSP build
# (static/js/alpine-csp.min.js) reads each expression as one name in a component
# registered in static/js/alpine-components.js; tests/test_csp_alpine_build.py
# holds that line.
CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        "default-src": ["'self'"],
        # NONCE: inline <script> blocks. unpkg: the integrity-pinned CDN fallback.
        "script-src": ["'self'", NONCE, "https://unpkg.com"],
        "style-src": ["'self'", "'unsafe-inline'"],  # Tailwind inline styles
        "img-src": ["'self'", "data:"],  # data: for inline QR codes
        "font-src": ["'self'"],
        "connect-src": ["'self'"],  # HTMX XHR
        "frame-ancestors": ["'none'"],
        "base-uri": ["'self'"],
        "form-action": ["'self'"],
    }
}

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# ── Auth ──────────────────────────────────────────────
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "/auth/login/"

# Password strength — enforced by RegistrationForm.clean() and Django's built-in
# password-change/reset forms. Without these, "1" is an acceptable password.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_REDIRECT_URL = "/hub/"
LOGOUT_REDIRECT_URL = "/"
SESSION_COOKIE_AGE = 86400  # 24 hours
SESSION_SAVE_EVERY_REQUEST = True
# Idle sign-out (apps/accounts/idle.py): no activity for this long and the next request signs
# the person out. The first coordinator asked for 5-10 minutes (2026-10-02); 15 was the
# recommendation under the founder's key, with a warning a minute before. One variable to tighten.
SESSION_IDLE_TIMEOUT_SECONDS = env.int("SESSION_IDLE_TIMEOUT_SECONDS", default=15 * 60)
# Codes by phone (apps/accounts/phone.py, docs/specs/phone-codes.md): OFF until the founder sets
# PHONE_CODES_ENABLED with all three Twilio Verify values. Switching it on makes the board send
# texts and place calls by itself, so it is his key, separate from merging the code.
PHONE_CODES_ENABLED = env.bool("PHONE_CODES_ENABLED", default=False)
# "firebase" now (about $0, texts only); "twilio" after the 501(c)(3) (texts and voice calls).
# The founder's call, 2026-10-03.
PHONE_CODES_PROVIDER = env("PHONE_CODES_PROVIDER", default="firebase")
FIREBASE_API_KEY = env("FIREBASE_API_KEY", default="")
TWILIO_ACCOUNT_SID = env("TWILIO_ACCOUNT_SID", default="")
TWILIO_AUTH_TOKEN = env("TWILIO_AUTH_TOKEN", default="")
TWILIO_VERIFY_SERVICE_SID = env("TWILIO_VERIFY_SERVICE_SID", default="")

# Use Argon2 if its backing library is installed, else fall back to PBKDF2.
# NOTE: import the `argon2` library itself — importing the hasher class always
# succeeds even when the library is missing, which silently broke auth before.
# IMPORTANT: when the library is absent, do NOT list the Argon2 hasher at all.
# Django must be able to load every hasher in the list; listing an unavailable
# one causes a hard crash when verifying a password that was hashed with it.
try:
    import argon2  # noqa: F401

    PASSWORD_HASHERS = [
        "django.contrib.auth.hashers.Argon2PasswordHasher",
        "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    ]
except ImportError:
    PASSWORD_HASHERS = [
        "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    ]

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
]

# ── Database ──────────────────────────────────────────
DATABASES = {"default": env.db("DATABASE_URL", default="sqlite:///db.sqlite3")}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ── Time ──────────────────────────────────────────────
# Eastern, the founder's call (2026-10-22). Unset, Django falls back to America/Chicago, which the
# board showed until then. Stored times stay UTC; this sets what pages, local dates and logs use.
TIME_ZONE = "America/New_York"
USE_TZ = True

# ── Cache / Sessions ──────────────────────────────────
REDIS_URL = env("REDIS_URL", default="")
# Default to a per-process in-memory cache, and define CACHES unconditionally so
# every settings module can introspect CACHES["default"]["BACKEND"] (production.py
# refuses to boot on LocMemCache — see its shared-cache guard).
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
if REDIS_URL:
    try:
        import django_redis  # noqa: F401

        CACHES = {"default": {"BACKEND": "django_redis.cache.RedisCache", "LOCATION": REDIS_URL}}
        SESSION_ENGINE = "django.contrib.sessions.backends.cache"
        SESSION_CACHE_ALIAS = "default"
    except ImportError:
        pass  # Redis not installed; use default cache

# ── Django-Q2 ─────────────────────────────────────────
Q_CLUSTER = {
    "name": "umi",
    "workers": 2,
    "recycle": 360,
    "timeout": 300,
    "retry": 360,  # Must be > timeout to avoid premature task re-triggers
    "orm": "default",  # Use ORM broker (works without Redis)
    # An overdue schedule runs once, then waits for its next slot. The default replays one
    # run per missed interval: production's first worker (2026-10-18) found every schedule
    # stuck at the 10-13 deploy, which meant ~140 back-to-back runs of each hourly sweep.
    # The sweeps act on everything stale in one run, so a replay only adds load (and
    # repeats the casework digest's email).
    "catch_up": False,
}

# ── Templates ─────────────────────────────────────────
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.communities.context_processors.umi_context",
                "apps.accounts.context_processors.idle_timeout",
                "apps.accounts.context_processors.phone_codes",
            ],
        },
    },
]

# ── Static ────────────────────────────────────────────
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {"staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"}}
# WhiteNoise serves this folder's files at the site root: /favicon.ico (option 302), which
# browsers and tools ask for by that fixed name. Only fixed-name files belong here; they get no
# hashed names and no long cache, so everything else stays in static/.
WHITENOISE_ROOT = BASE_DIR / "root_files"

# ── Email ─────────────────────────────────────────────
# Console backend for dev; set EMAIL_BACKEND to django.core.mail.backends.smtp.EmailBackend
# in production and configure SMTP settings via environment variables.
EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="noreply@localhost")
SERVER_EMAIL = env("SERVER_EMAIL", default=DEFAULT_FROM_EMAIL)

# SMTP settings (only used when EMAIL_BACKEND is smtp)
EMAIL_HOST = env("EMAIL_HOST", default="localhost")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
EMAIL_USE_SSL = env.bool("EMAIL_USE_SSL", default=False)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=10)
# A link that sets a new password works for a day, the longest NIST allows for a recovery code sent by email
# (SP 800-63B-4, 4.2.1.2). Django's own default is three days. The email and the page say "one day".
PASSWORD_RESET_TIMEOUT = 24 * 60 * 60

# Subject prefix for admin error emails
EMAIL_SUBJECT_PREFIX = env("EMAIL_SUBJECT_PREFIX", default="[UMI] ")

# ── Rate Limiting ─────────────────────────────────────
RATELIMIT_USE_CACHE = "default"
# Paths the AuthRateLimitMiddleware throttles (POST). Empty = inert.
RATELIMIT_AUTH_PATHS = (
    "/auth/login/",
    "/auth/register/",
    "/auth/password/reset/",
    "/auth/username/recover/",
    "/auth/recover/code/",  # printed recovery code: IP + username buckets (account-recovery.md §B)
    "/auth/recover/phone/",  # codes by phone, both steps (phone-codes.md)
    "/admin/login/",
)
# Third-party django_ratelimit (RegisterView/UMILoginView key="ip") must read
# the SAME trusted IP the rest of the app uses, not REMOTE_ADDR — behind Caddy
# REMOTE_ADDR is the proxy's constant docker-net address, so every user would
# share one throttle bucket. A dotted path resolves to a callable that Django
# calls with the request: we point it at client_ip() itself (one source of IP
# truth), which reads the Caddy-set X-Real-IP and falls back to REMOTE_ADDR —
# so it never raises ImproperlyConfigured when the header is absent (a bare
# "HTTP_X_REAL_IP" string key would 500 on any request that skipped Caddy).
RATELIMIT_IP_META_KEY = "apps.accounts.ratelimit.client_ip"

# ── Geolocking (docs/specs/geolocking.md) ─────────────
# Gate who can SIGN UP by country, never who can read. EVERYTHING DEFAULTS OFF: UMI is meant to be
# self-hosted anywhere, so a lock belongs to one deployment's .env, never to the code.
GEO_DB_PATH = env("GEO_DB_PATH", default="")  # DB-IP "IP to Country Lite" .mmdb (CC BY 4.0)
GEO_COUNT = env.bool("GEO_COUNT", default=False)  # Phase 0: count sign-up attempts per country
GEO_ALLOWED_COUNTRIES = [c.strip().upper() for c in env.list("GEO_ALLOWED_COUNTRIES", default=[]) if c.strip()]
GEO_REGION_LABEL = env("GEO_REGION_LABEL", default="")  # e.g. "the United States", for the refusal page
GEO_GATED_PATHS = ("/auth/register/",)
GEO_GATE_ADMIN = env.bool("GEO_GATE_ADMIN", default=False)  # opt-in: can lock a travelling admin out

# ── Admin second factor ───────────────────────────────
# The admin needs a session that passed the second factor (apps/accounts/admin_site.py; site
# scan 2026-12-12). Off here, so development and the test suite keep a plain admin; production
# turns it on (config/settings/production.py).
ADMIN_REQUIRE_2FA = env.bool("ADMIN_REQUIRE_2FA", default=False)

# ── Health Check ──────────────────────────────────────
HEALTH_CHECK_TOKEN = env("HEALTH_CHECK_TOKEN", default="")
# The commit the image was built from (docker build --build-arg GIT_SHA=...); /health/ reports it.
# Baked into the image, never set in .env: a value there would outlive the image it described.
GIT_SHA = env("GIT_SHA", default="")
