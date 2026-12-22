"""
Dépôt et suivi des suggestions d'amélioration.

Le panneau flottant est chargé en HTMX depuis n'importe quel écran ; la liste
et l'export permettent de reprendre les remarques en développement.
"""

import io
import zipfile
from datetime import date
from urllib.parse import urlsplit

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.accounts.decorators import group_required

from .forms import SuggestionForm
from .models import StatutSuggestion, Suggestion


def _chemin_courant(request) -> str:
    """Chemin de la page depuis laquelle le panneau est ouvert (en-tête HTMX)."""
    url = request.headers.get("HX-Current-URL", "")
    if not url:
        return ""
    decoupe = urlsplit(url)
    chemin = decoupe.path or ""
    if decoupe.query:
        chemin = f"{chemin}?{decoupe.query}"
    return chemin[:255]


@login_required
def panneau(request):
    """Formulaire du panneau flottant (chargé à la première ouverture)."""
    form = SuggestionForm(initial={"page_url": _chemin_courant(request)})
    return render(request, "suggestions/partials/_panneau.html", {"form": form})


@login_required
def creer(request):
    """Enregistre une suggestion déposée depuis le panneau flottant."""
    if request.method != "POST":
        return redirect("suggestions:liste")

    form = SuggestionForm(request.POST, request.FILES)
    if not form.is_valid():
        return render(request, "suggestions/partials/_panneau.html", {"form": form})

    suggestion = form.save(commit=False)
    suggestion.auteur = request.user
    suggestion.save()
    return render(request, "suggestions/partials/_merci.html", {"suggestion": suggestion})


@login_required
def liste(request):
    """Toutes les suggestions de l'équipe, filtrables par statut."""
    suggestions = Suggestion.objects.select_related("auteur")

    statut = request.GET.get("statut", "")
    if statut in StatutSuggestion.values:
        suggestions = suggestions.filter(statut=statut)

    paginator = Paginator(suggestions, 20)
    page = paginator.get_page(request.GET.get("page"))

    contexte = {
        "page_obj": page,
        "statut_actif": statut,
        "statuts": StatutSuggestion.choices,
        "onglets": _onglets(),
        "est_cdt": _est_cdt(request.user),
    }
    return render(request, "suggestions/liste.html", contexte)


def _onglets() -> list[tuple[str, str, int]]:
    """Un onglet de filtre par statut, avec son nombre de suggestions."""
    comptes = {
        ligne["statut"]: ligne["total"]
        for ligne in Suggestion.objects.values("statut").annotate(total=Count("statut"))
    }
    return [(valeur, libelle, comptes.get(valeur, 0)) for valeur, libelle in StatutSuggestion.choices]


def _est_cdt(utilisateur) -> bool:
    return utilisateur.groups.filter(name="CDT").exists()


@group_required("CDT")
def changer_statut(request, pk):
    """Avancement d'une suggestion (réservé au chef de travaux)."""
    suggestion = get_object_or_404(Suggestion, pk=pk)

    if request.method == "POST":
        statut = request.POST.get("statut", "")
        if statut in StatutSuggestion.values:
            suggestion.statut = statut
        suggestion.reponse = (request.POST.get("reponse") or "").strip()
        suggestion.save(update_fields=["statut", "reponse", "updated_at"])

    contexte = {
        "suggestion": suggestion,
        "statuts": StatutSuggestion.choices,
        "est_cdt": True,
    }
    return render(request, "suggestions/partials/_carte.html", contexte)


@login_required
def exporter(request):
    """
    Archive ZIP des suggestions : un fichier Markdown et les captures.

    C'est ce fichier qui est transmis au développement.
    """
    suggestions = Suggestion.objects.select_related("auteur")
    statut = request.GET.get("statut", "")
    if statut in StatutSuggestion.values:
        suggestions = suggestions.filter(statut=statut)

    suggestions = list(suggestions)
    if not suggestions:
        messages.warning(request, "Aucune suggestion à exporter.")
        return redirect("suggestions:liste")

    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("suggestions.md", _markdown(suggestions, archive))

    reponse = HttpResponse(tampon.getvalue(), content_type="application/zip")
    reponse["Content-Disposition"] = f'attachment; filename="suggestions-isma-{date.today().isoformat()}.zip"'
    return reponse


def _markdown(suggestions, archive) -> str:
    """Construit le fichier Markdown et ajoute les captures à l'archive."""
    lignes = [
        "# Suggestions d'amélioration — ISMA",
        "",
        f"Export du {date.today().strftime('%d/%m/%Y')} — {len(suggestions)} suggestion(s).",
        "",
    ]

    for suggestion in suggestions:
        lignes.append(f"## #{suggestion.pk} — {suggestion.get_statut_display()}")
        lignes.append("")
        lignes.append(
            f"- Déposée le {timezone.localtime(suggestion.created_at).strftime('%d/%m/%Y à %H:%M')} "
            f"par {suggestion.auteur_affiche}"
        )
        if suggestion.page_url:
            lignes.append(f"- Écran concerné : `{suggestion.page_url}`")

        nom_capture = _ajouter_capture(suggestion, archive)
        if nom_capture:
            lignes.append(f"- Capture : `{nom_capture}`")

        lignes.append("")
        lignes.append(suggestion.message.strip())
        lignes.append("")
        if suggestion.reponse.strip():
            lignes.append(f"> Suite donnée : {suggestion.reponse.strip()}")
            lignes.append("")

    return "\n".join(lignes)


def _ajouter_capture(suggestion, archive) -> str:
    """Ajoute la capture à l'archive et renvoie son nom, ou "" s'il n'y en a pas."""
    if not suggestion.capture:
        return ""

    extension = (suggestion.capture.name.rsplit(".", 1) + ["png"])[1]
    nom = f"captures/{suggestion.pk}.{extension}"
    try:
        with suggestion.capture.open("rb") as fichier:
            archive.writestr(nom, fichier.read())
    except (FileNotFoundError, OSError):
        return ""
    return nom
