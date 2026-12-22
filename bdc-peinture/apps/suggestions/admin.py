from django.contrib import admin

from .models import Suggestion


@admin.register(Suggestion)
class SuggestionAdmin(admin.ModelAdmin):
    list_display = ("pk", "auteur", "statut", "created_at", "page_url")
    list_filter = ("statut", "created_at")
    search_fields = ("message", "reponse", "auteur__username")
    readonly_fields = ("created_at", "updated_at")
