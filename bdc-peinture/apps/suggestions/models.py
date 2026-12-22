"""
Suggestions d'amélioration déposées par les utilisateurs depuis l'application.
"""

import os
from datetime import date

from django.conf import settings
from django.db import models


def capture_upload_path(instance, filename: str) -> str:
    """Stocke les captures dans suggestions/<annee>/<mois>/<fichier>."""
    aujourdhui = date.today()
    return f"suggestions/{aujourdhui.year}/{aujourdhui.month:02d}/{os.path.basename(filename)}"


class StatutSuggestion(models.TextChoices):
    NOUVELLE = "NOUVELLE", "Nouvelle"
    EN_COURS = "EN_COURS", "En cours"
    FAITE = "FAITE", "Faite"
    ABANDONNEE = "ABANDONNEE", "Abandonnée"


class Suggestion(models.Model):
    """Une remarque ou idée d'amélioration, saisie à chaud depuis n'importe quel écran."""

    auteur = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="suggestions",
        verbose_name="Auteur",
    )
    message = models.TextField(verbose_name="Suggestion")
    page_url = models.CharField(
        max_length=255,
        blank=True,
        verbose_name="Écran concerné",
        help_text="Adresse de la page depuis laquelle la suggestion a été déposée.",
    )
    capture = models.ImageField(
        upload_to=capture_upload_path,
        blank=True,
        verbose_name="Capture d'écran",
    )
    statut = models.CharField(
        max_length=20,
        choices=StatutSuggestion.choices,
        default=StatutSuggestion.NOUVELLE,
        db_index=True,
        verbose_name="Statut",
    )
    reponse = models.TextField(blank=True, verbose_name="Suite donnée")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Déposée le")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Suggestion"
        verbose_name_plural = "Suggestions"

    def __str__(self) -> str:
        return f"#{self.pk} — {self.message[:60]}"

    @property
    def lien_ecran(self) -> str:
        """
        Lien cliquable vers l'écran concerné.

        Le champ est rempli par le navigateur : on ne renvoie que les chemins
        internes à l'application, jamais une adresse extérieure.
        """
        url = (self.page_url or "").strip()
        if url.startswith("/") and not url.startswith("//"):
            return url
        return ""

    @property
    def auteur_affiche(self) -> str:
        nom = self.auteur.get_full_name().strip()
        return nom or self.auteur.username
