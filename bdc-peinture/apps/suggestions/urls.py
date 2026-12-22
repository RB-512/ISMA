from django.urls import path

from . import views

app_name = "suggestions"

urlpatterns = [
    path("suggestions/", views.liste, name="liste"),
    path("suggestions/panneau/", views.panneau, name="panneau"),
    path("suggestions/creer/", views.creer, name="creer"),
    path("suggestions/export/", views.exporter, name="exporter"),
    path("suggestions/<int:pk>/statut/", views.changer_statut, name="changer_statut"),
]
