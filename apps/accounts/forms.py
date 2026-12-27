"""Account forms: registration and login."""

import re

from django import forms
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm

from .usernames import account_named, fit, same_but_for_capitals

User = get_user_model()

# On a username box: leave the letters the way they were typed. A phone otherwise capitalizes the
# first one and "corrects" a name it does not know.
NAME_AS_TYPED = {"autocapitalize": "none", "autocorrect": "off", "spellcheck": "false", "autocomplete": "username"}
NAME_TAKEN = "Someone already has that name. Try adding a number."


class ConfirmedEmailPasswordResetForm(PasswordResetForm):
    """Password reset that mails ONLY an address its owner has proven (#172).

    Stock reset trusted whatever sat in User.email. A typo at sign-up made a stranger's
    inbox the account's recovery path: they request a reset, receive a working link,
    and own the account — and the holder did nothing wrong beyond one typo.

    The view answers identically whether this yields a user or not (Django always
    redirects to the done page), so gating here adds no enumeration signal.
    """

    def get_users(self, email):
        found = super().get_users(email)
        return (u for u in found if u.email_confirmed_at is not None and same_but_for_capitals(u.email, email))


class RegistrationForm(forms.ModelForm):
    """Registration with optional email.

    `email` is deliberately NOT a model field here, for the same reason ProfileForm's
    is not (#169): saving would write User.email unproven. The view sends the address a
    link instead, and the click writes it (docs/specs/email-confirmation.md, option C).
    """

    field_order = ["username", "email", "password", "password_confirm"]

    email = forms.EmailField(
        required=False,
        widget=forms.EmailInput(
            attrs={
                "class": "w-full border border-gray-300 rounded-lg px-3 py-3 text-base min-h-[44px]",
                "placeholder": "Email (optional)",
            }
        ),
    )
    password = forms.CharField(
        widget=forms.PasswordInput(
            attrs={
                "class": "w-full border border-gray-300 rounded-lg px-3 py-3 text-base min-h-[44px]",
                "placeholder": "Choose a password",
            }
        )
    )
    password_confirm = forms.CharField(
        widget=forms.PasswordInput(
            attrs={
                "class": "w-full border border-gray-300 rounded-lg px-3 py-3 text-base min-h-[44px]",
                "placeholder": "Confirm password",
            }
        )
    )

    class Meta:
        model = User
        fields = ["username"]
        widgets = {
            "username": forms.TextInput(
                attrs={
                    "class": "w-full border border-gray-300 rounded-lg px-3 py-3 text-base min-h-[44px]",
                    "placeholder": "Choose a username",
                    **NAME_AS_TYPED,
                }
            ),
        }
        help_texts = {"username": "This is for signing in, and it can't be changed later. Spaces don't count."}
        error_messages = {"username": {"unique": NAME_TAKEN}}

    def clean_username(self):
        """What a username can't hold is left out, never a reason to turn someone away (fit).

        Unique ignoring case (2026-10 bug hunt, L31). The column is unique only exactly, so
        "Maria" could register beside "maria" and pass as her wherever a person types a name (a
        vouch, a coordinator reset). Same words as the built-in unique check: no new oracle."""
        typed = self.cleaned_data.get("username") or ""
        username = fit(User.normalize_username(typed))  # the way the account will be saved
        if not re.search(r"\w", username):
            raise forms.ValidationError("Use letters or numbers for your username.")
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError(NAME_TAKEN)
        self.username_changed = username != typed
        return username

    def username_note(self, whose="Your"):
        """One line for the next page when the name isn't what they typed, or nothing."""
        if not getattr(self, "username_changed", False):
            return ""
        return f"{whose} username is {self.cleaned_data['username']}, with no spaces or marks in it."

    def clean_email(self):
        # No uniqueness check and no "already in use" error (#171). This form writes no
        # address, so there is nothing to collide with, and answering differently for a
        # taken address told any stranger who has an account here. The collision is
        # handled by what gets SENT: a link, or a notice to the address's owner.
        return self.cleaned_data.get("email") or None

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        if password != cleaned.get("password_confirm"):
            self.add_error("password_confirm", "Passwords do not match.")
        if password:
            # Validate against a user carrying the SUBMITTED username/email:
            # self.instance isn't populated until _post_clean(), which runs AFTER
            # clean(), so passing it here gave UserAttributeSimilarityValidator an
            # empty username and a password equal to the username slipped through.
            probe = User(username=cleaned.get("username") or "", email=cleaned.get("email") or "")
            try:
                password_validation.validate_password(password, probe)
            except forms.ValidationError as exc:
                self.add_error("password", exc)
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password"])
        if commit:
            user.save()
        return user


class LoginForm(AuthenticationForm):
    error_messages = {
        **AuthenticationForm.error_messages,
        # The stock words say capitals may count in both boxes. In the username they no longer do.
        "invalid_login": "That username and password don't match. Check both and try again. "
        "Capital letters count in the password.",
    }

    username = forms.CharField(
        widget=forms.TextInput(
            attrs={
                "class": "w-full border border-gray-300 rounded-lg px-3 py-3 text-base min-h-[44px]",
                "placeholder": "Username",
                **NAME_AS_TYPED,
            }
        )
    )
    password = forms.CharField(
        widget=forms.PasswordInput(
            attrs={
                "class": "w-full border border-gray-300 rounded-lg px-3 py-3 text-base min-h-[44px]",
                "placeholder": "Password",
            }
        )
    )

    def clean_username(self):
        """Any capitals will do, and spaces don't count (usernames.py). Only the name is matched this
        way: the password is still checked against that one account, and the backend is untouched."""
        typed = self.cleaned_data["username"]
        account = account_named(typed)
        return account.get_username() if account else typed


INPUT_CLASS = "w-full border border-gray-300 rounded-lg px-3 py-3 text-base min-h-[44px]"


class ProfileForm(forms.ModelForm):
    """Form for updating user profile (email, phone).

    `email` is deliberately NOT a model field here any more. It used to be, and
    saving this form wrote User.email straight to the row with nothing
    confirming that the person owns the address. Two live consequences:

      * A typo'd address silently becomes the account's recovery path. Password
        reset then mails a reset link to a stranger, who can take the account.
        The user has to do nothing wrong beyond mistyping once.
      * email is unique=True, so claiming an address you do not own denies it to
        its real owner permanently.

    The field still renders here, because account settings is where people
    already look for it. It is now a REQUEST: SettingsView mails a confirmation
    link to the submitted address and writes nothing until it is clicked.
    See docs/specs/account-recovery.md §A.
    """

    email = forms.EmailField(
        required=False,
        widget=forms.EmailInput(
            attrs={
                "class": INPUT_CLASS,
                "placeholder": "Email (optional)",
            }
        ),
        help_text="We'll send a confirmation link before this is saved.",
    )
    # Changing the email changes where a password reset goes, so it takes the password, not just
    # a signed-in browser: a borrowed tablet or a stolen cookie could move the account's recovery
    # to another inbox (2026-10 bug hunt, L48). Phone and notification saves do not ask for it.
    current_password = forms.CharField(
        required=False,
        strip=False,
        label="Current password",
        widget=forms.PasswordInput(attrs={"class": INPUT_CLASS, "autocomplete": "current-password"}),
        help_text="Needed only to change your email.",
    )
    # #210 (the founder's key "91"): declared here, not left to the model's max_length=5, so a
    # ZIP+4 is accepted and cut to five digits instead of refused for its length.
    postal_code = forms.CharField(
        required=False,
        max_length=10,
        label="ZIP code",
        widget=forms.TextInput(
            attrs={
                "class": INPUT_CLASS,
                "placeholder": "ZIP code (optional)",
                "inputmode": "numeric",
                "autocomplete": "postal-code",
            }
        ),
        help_text="Never shown to anyone else. It only puts help near you first.",
    )

    class Meta:
        model = User
        fields = ["phone", "postal_code", "email_notifications"]
        widgets = {
            "email": forms.EmailInput(
                attrs={
                    "class": INPUT_CLASS,
                    "placeholder": "Email (optional)",
                }
            ),
            "phone": forms.TextInput(
                attrs={
                    "class": INPUT_CLASS,
                    "placeholder": "Phone (optional)",
                }
            ),
            "email_notifications": forms.CheckboxInput(attrs={"class": "accent-[var(--umi-primary)] w-5 h-5"}),
        }
        labels = {"email_notifications": "Email me when something needs my attention"}
        help_texts = {
            "email_notifications": "Turn this off and you'll still see everything in the app — we just won't email you."
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Not a model field since #256, so ModelForm does not pre-fill it: the owner still sees
        # their own ZIP on this page.
        if self.instance.pk and "postal_code" not in self.initial:
            self.initial["postal_code"] = self.instance.postal_code

    def save(self, commit=True):
        # postal_code is a property over two encrypted columns (#256), not a model field, so the
        # ModelForm machinery does not copy it onto the instance: do it here.
        self.instance.postal_code = self.cleaned_data.get("postal_code", "")
        return super().save(commit=commit)

    def clean_postal_code(self):
        from apps.communities.nearby import normalize_zip

        value = normalize_zip(self.cleaned_data.get("postal_code"))
        if value is None:
            raise forms.ValidationError("A 5-digit ZIP code, like 10001.")
        return value

    def clean_email(self):
        # No uniqueness check and no "already in use" error, deliberately. This
        # form no longer writes the column, so there is nothing to collide with
        # yet — and answering differently for a taken address would turn account
        # settings into the enumeration oracle that password reset and username
        # recovery both refuse to be. The collision is handled where it actually
        # matters, at confirmation time, and it answers like success there too.
        return self.cleaned_data.get("email") or None

    def clean(self):
        data = super().clean()
        requested = data.get("email")
        if requested and requested != self.instance.email:
            password = data.get("current_password") or ""
            if not password:
                self.add_error("current_password", "Enter your current password to change your email.")
            elif not self.instance.check_password(password):
                self.add_error("current_password", "That password didn't match.")
        return data


class OTPTokenForm(forms.Form):
    """The second-factor code: 6 digits from the app, or a static recovery
    token. Validation is match_token's job — this only normalizes input."""

    token = forms.CharField(
        min_length=6,
        max_length=16,
        label="Verification code",
        widget=forms.TextInput(
            attrs={
                "class": "w-full border border-gray-300 rounded-lg px-3 py-3 text-base min-h-[44px]",
                "placeholder": "6-digit code",
                "autocomplete": "one-time-code",
                "inputmode": "numeric",
                "autofocus": True,
            }
        ),
    )

    def clean_token(self):
        return self.cleaned_data["token"].strip().replace(" ", "")


class UsernameRecoveryForm(forms.Form):
    """Logged-out username recovery: an email address, nothing else. The view
    never reveals whether the address exists (no user enumeration)."""

    email = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(
            attrs={
                "class": "w-full border border-gray-300 rounded-lg px-3 py-3 text-base min-h-[44px]",
                "placeholder": "your@email.com",
            }
        ),
    )


class RecoveryCodeForm(forms.Form):
    """Logged-out recovery with the printed code (docs/specs/account-recovery.md §B).
    Username + code; the view gives one answer for every failure (no enumeration)."""

    _input = "w-full border border-gray-300 rounded-lg px-3 py-3 text-base min-h-[44px]"

    username = forms.CharField(
        label="Username",
        max_length=150,
        widget=forms.TextInput(attrs={"class": _input, "autocomplete": "username", "autocapitalize": "none"}),
    )
    code = forms.CharField(
        label="Recovery code",
        max_length=40,
        help_text="The code on your paper, like K4M2-9XQ7-BT3W. Capital letters or small, dashes or not.",
        widget=forms.TextInput(
            attrs={
                "class": _input + " font-mono tracking-widest uppercase",
                "autocomplete": "off",
                "autocapitalize": "characters",
                "spellcheck": "false",
            }
        ),
    )


class StaffUnlockForm(forms.Form):
    """The admin unlock (account-recovery.md §A4): exact username and a reason, both required."""

    _input = "w-full border border-gray-300 rounded-lg px-3 py-3 text-base min-h-[44px]"

    username = forms.CharField(
        label="Exact username",
        max_length=150,
        widget=forms.TextInput(attrs={"class": _input, "autocomplete": "off", "autocapitalize": "none"}),
    )
    reason = forms.CharField(
        label="Why, and how you confirmed it is them",
        min_length=10,
        max_length=1000,
        widget=forms.Textarea(attrs={"class": _input, "rows": 3}),
    )


class PhoneCodeForm(forms.Form):
    """The 6 digits a person types back from a text or a call (docs/specs/phone-codes.md).
    Checking the code is Twilio's job; this only tidies what was typed."""

    code = forms.CharField(
        label="Code",
        max_length=12,
        help_text="The 6 numbers we texted or read to you.",
        widget=forms.TextInput(
            attrs={
                "class": INPUT_CLASS + " font-mono tracking-widest",
                "inputmode": "numeric",
                "autocomplete": "one-time-code",
            }
        ),
    )

    def clean_code(self):
        digits = "".join(ch for ch in self.cleaned_data["code"] if ch.isdigit())
        if len(digits) != 6:
            raise forms.ValidationError("The code is 6 numbers.")
        return digits


class PhoneRecoverForm(forms.Form):
    """Logged-out: whose account, and text or call. One answer for every username."""

    username = forms.CharField(
        label="Username",
        max_length=150,
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "autocomplete": "username", "autocapitalize": "none"}),
    )
    channel = forms.ChoiceField(
        label="How should we send the code?",
        choices=[("sms", "Text me the code"), ("call", "Call me and read it out (works on a landline)")],
        initial="sms",
        widget=forms.RadioSelect,
    )
