from django import forms

from .models import Suggestion

TAILLE_MAX_CAPTURE = 5 * 1024 * 1024  # 5 Mo


class SuggestionForm(forms.ModelForm):
    """Formulaire du panneau flottant : un message, une capture facultative."""

    class Meta:
        model = Suggestion
        fields = ["message", "capture", "page_url"]
        widgets = {
            "message": forms.Textarea(
                attrs={
                    "rows": 4,
                    "placeholder": "Ce qui vous gêne, ce qui manque, ce qui irait plus vite autrement...",
                }
            ),
            "page_url": forms.HiddenInput(),
        }

    def clean_capture(self):
        capture = self.cleaned_data.get("capture")
        if capture and capture.size > TAILLE_MAX_CAPTURE:
            raise forms.ValidationError("La capture est trop lourde (5 Mo maximum).")
        return capture

    def clean_page_url(self):
        """N'accepte qu'un chemin interne à l'application."""
        url = (self.cleaned_data.get("page_url") or "").strip()
        if not url.startswith("/") or url.startswith("//"):
            return ""
        return url[:255]
