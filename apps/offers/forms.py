from django import forms

from apps.communities.areas import fit_area_field
from apps.communities.validators import sanitize_text_field

from .models import Offer

INPUT = "umi-input"


class OfferForm(forms.ModelForm):
    # #210 (the founder's key "91"): how far the helper will go, asked in miles and kept in km in
    # Offer.radius, which federation already sends as radius_km. Empty means any distance.
    radius_miles = forms.IntegerField(
        required=False,
        min_value=1,
        max_value=500,
        widget=forms.NumberInput(attrs={"class": INPUT, "inputmode": "numeric", "placeholder": "e.g., 5"}),
    )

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
        error_messages = {"category": {"required": "Pick what you can help with, so the right neighbor sees it."}}

    def clean_title(self):
        """Trimmed. A listed word flags the saved post for review; it never refuses it."""
        return sanitize_text_field(self.cleaned_data.get("title", ""))

    def clean_description(self):
        """Trimmed. A listed word flags the saved post for review; it never refuses it."""
        return sanitize_text_field(self.cleaned_data.get("description", ""))

    def clean(self):
        """A category that requires a tag takes offers only from members holding it, verified (402)."""
        cleaned = super().clean()
        category = cleaned.get("category")
        if category is not None and not category.helper_allowed(self.member):
            self.add_error("category", category.helper_refusal())
        return cleaned

    def __init__(self, *args, community=None, member=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.community = community
        self.member = member
        if community:
            self.fields["category"].queryset = community.categories.filter(is_active=True)
        fit_area_field(self, community, {"class": INPUT})

    def save(self, commit=True):
        from apps.communities.nearby import miles_to_km

        offer = super().save(commit=False)
        offer.community = self.community
        offer.offerer = self.member
        miles = self.cleaned_data.get("radius_miles")
        offer.radius = miles_to_km(miles) if miles else None
        if commit:
            offer.save()
        return offer
