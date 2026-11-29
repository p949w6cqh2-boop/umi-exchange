from django import forms

from apps.communities.areas import fit_area_field
from apps.communities.validators import sanitize_text_field

from .models import Offer

INPUT = "umi-input"


class OfferForm(forms.ModelForm):
    class Meta:
        model = Offer
        fields = ["category", "title", "description", "neighborhood", "contact_pref"]
        widgets = {
            "category": forms.HiddenInput(),
            "title": forms.TextInput(
                attrs={"class": INPUT, "placeholder": "What can you help with?", "maxlength": 200}
            ),
            "description": forms.Textarea(
                attrs={"class": INPUT, "rows": 4, "placeholder": "Describe your experience..."}
            ),
            "neighborhood": forms.TextInput(attrs={"class": INPUT, "placeholder": "e.g., Westside, near the park"}),
            "contact_pref": forms.RadioSelect(),
        }

    def clean_title(self):
        """Trimmed. A listed word flags the saved post for review; it never refuses it."""
        return sanitize_text_field(self.cleaned_data.get("title", ""))

    def clean_description(self):
        """Trimmed. A listed word flags the saved post for review; it never refuses it."""
        return sanitize_text_field(self.cleaned_data.get("description", ""))

    def __init__(self, *args, community=None, member=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.community = community
        self.member = member
        if community:
            self.fields["category"].queryset = community.categories.filter(is_active=True)
        fit_area_field(self, community, {"class": INPUT})

    def save(self, commit=True):
        offer = super().save(commit=False)
        offer.community = self.community
        offer.offerer = self.member
        if commit:
            offer.save()
        return offer
