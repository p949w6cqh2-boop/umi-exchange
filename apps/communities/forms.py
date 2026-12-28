from django import forms
from django.utils.html import format_html

from apps.accounts.usernames import looks_like_contact

from .models import Community
from .names import plain, says_when_they_joined
from .validators import sanitize_text_field

INPUT = "w-full border border-gray-300 rounded-lg px-3 py-3 text-base min-h-[44px]"


class BoardNameMixin(forms.Form):
    """The box for the name neighbors see. Left empty, it is the username, and the page says so first.

    A username can be an email address or a phone number, and either was then shown to everyone on
    the board, where nobody could change it (2026-12-27). Now that person is asked for a name.
    """

    display_name = forms.CharField(
        label="Your name on the board",
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={"class": INPUT, "placeholder": "What neighbors call you"}),
    )

    def __init__(self, *args, username="", **kwargs):
        super().__init__(*args, **kwargs)
        self.username = username
        self.needs_a_name = looks_like_contact(username) or says_when_they_joined(username)
        box = self.fields["display_name"]
        if self.needs_a_name:
            box.help_text = "Neighbors see this, so it can't be your email or your phone number."
        else:
            box.help_text = format_html(
                "Neighbors see this. Leave it empty and they'll see <strong>{}</strong>.", username
            )

    def clean_display_name(self):
        name = sanitize_text_field(self.cleaned_data.get("display_name", ""))
        if not plain(name):
            name = ""  # nothing anybody could see, so it's an empty box
        if looks_like_contact(name):
            raise forms.ValidationError(
                "Everyone on the board sees this name, so don't use your email or phone number."
            )
        if says_when_they_joined(name):
            raise forms.ValidationError(
                "Just your name, please. If two people here share one, the board adds the day each of them joined."
            )
        if not name and self.needs_a_name:
            raise forms.ValidationError("What should neighbors call you? A first name is enough.")
        return name

    def board_name(self):
        """What they typed, or their username, cut to what a board name can hold."""
        return self.cleaned_data.get("display_name") or self.username[:100]


class CommunityCreateForm(BoardNameMixin, forms.ModelForm):
    class Meta:
        model = Community
        fields = ["name", "description", "visibility"]
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT, "placeholder": "Community name"}),
            "description": forms.Textarea(attrs={"class": INPUT, "rows": 3, "placeholder": "Optional description"}),
            "visibility": forms.Select(attrs={"class": INPUT}),
        }


class CommunitySettingsForm(forms.ModelForm):
    class Meta:
        model = Community
        fields = ["name", "description", "visibility", "listed"]
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT, "placeholder": "Community name"}),
            "description": forms.Textarea(attrs={"class": INPUT, "rows": 3, "placeholder": "Optional description"}),
            "visibility": forms.Select(attrs={"class": INPUT}),
            "listed": forms.CheckboxInput(attrs={"class": "accent-[var(--umi-primary)] w-5 h-5"}),
        }
        labels = {"listed": "List this community in the public directory"}
        help_texts = {
            "listed": (
                "Anyone can then see its name and description on the communities page. "
                "The invite code is never shown there: people still need it from you."
            )
        }


class JoinForm(BoardNameMixin):
    join_code = forms.CharField(
        max_length=12,
        widget=forms.TextInput(
            attrs={
                "class": f"{INPUT} text-2xl font-mono tracking-[0.3em] text-center uppercase",
                "placeholder": "AK7X9M2P",
                "maxlength": 12,
            }
        ),
    )
