"""Statistiques pour Monitor. Copier ce fichier à côté de settings, puis suivre le README voisin.

Ne renvoie que des nombres : aucun nom, e-mail, téléphone ni identifiant ne sort du site.
Sans la variable MONITOR_CLE (32 caractères minimum), l'adresse répond 404.
"""
import hmac
import os
from datetime import timedelta

import django
from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import FieldDoesNotExist
from django.db.models import Count, Max, Q
from django.db.models.functions import TruncDate
from django.http import Http404, JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

DELAI = timedelta(minutes=15)  # un paiement plus récent est peut-être encore en cours
PERIODES = {"h24": timedelta(days=1), "j7": timedelta(days=7), "j30": timedelta(days=30)}


def _champ(modele, *noms):
    for nom in noms:
        try:
            modele._meta.get_field(nom)
            return nom
        except FieldDoesNotExist:
            continue
    return None


def _depuis(champ, maintenant):
    return {cle: Count("pk", filter=Q(**{f"{champ}__gte": maintenant - d})) for cle, d in PERIODES.items()}


def _paiements(maintenant):
    """Réussites et essais, sans montant ni client. La date utilisée est celle de l'essai : toujours remplie, elle."""
    r = getattr(settings, "MONITOR_PAIEMENTS", None)
    if not r:
        return None
    date, reussi = r["date"], Q(**{f"{r['statut']}__in": r["reussis"]})
    essais = apps.get_model(r["modele"])._default_manager.all()
    if r.get("exclure"):
        essais = essais.exclude(**r["exclure"])
    dernier = essais.filter(reussi).aggregate(d=Max(date))["d"]
    if not dernier:
        return None  # aucune vente à ce jour : rien à comparer
    fin, silence = maintenant - DELAI, maintenant - dernier
    entre = lambda a, b: Q(**{f"{date}__gt": a, f"{date}__lte": b})  # noqa: E731
    mois = essais.filter(entre(dernier - timedelta(days=28), dernier))
    # Réussites pendant les mêmes heures, chacune des 4 semaines précédentes.
    debut = max(dernier, maintenant - timedelta(days=1))
    semaines = [essais.filter(reussi & entre(debut - timedelta(weeks=n), fin - timedelta(weeks=n))).count() if debut < fin else 0 for n in range(1, 5)]
    return {"dernier": int(dernier.timestamp()), "silence": int(silence.total_seconds()),
            "clients_sans_succes": essais.filter(entre(dernier, fin)).aggregate(n=Count(r["client"], distinct=True))["n"],
            "essais": mois.count(), "reussis": mois.filter(reussi).count(), "semaines": semaines,
            **essais.filter(reussi).aggregate(**_depuis(date, maintenant))}


def _calculer():
    maintenant, User = timezone.now(), get_user_model()
    comptes = User._default_manager.all()
    if _champ(User, "deleted_at"):
        comptes = comptes.filter(deleted_at__isnull=True)
    utilisateurs = {"total": comptes.count()}
    inscription = _champ(User, "date_joined", "created_at")
    if inscription:
        utilisateurs["inscrits"] = comptes.aggregate(**_depuis(inscription, maintenant))
        jours = (comptes.filter(**{f"{inscription}__gte": maintenant - timedelta(days=30)})
                 .annotate(jour=TruncDate(inscription)).values("jour").annotate(n=Count("pk")).order_by("jour"))
        utilisateurs["par_jour"] = [{"jour": x["jour"].isoformat(), "n": x["n"]} for x in jours]
    if apps.is_installed("rest_framework_simplejwt.token_blacklist"):
        # Chaque connexion ou renouvellement de session y laisse une trace, contrairement à last_login.
        sessions = apps.get_model("token_blacklist", "OutstandingToken").objects.all()
        utilisateurs["connectes"] = sessions.aggregate(**{
            cle: Count("user", distinct=True, filter=Q(created_at__gte=maintenant - d)) for cle, d in PERIODES.items()})
    elif _champ(User, "last_login"):
        connectes = comptes.aggregate(**_depuis("last_login", maintenant))
        # Rien en 30 jours : le site n'enregistre pas les connexions. Mieux vaut le dire qu'afficher 0.
        utilisateurs["connectes"] = connectes if connectes["j30"] else None
    activite = []
    for nom, chemin in getattr(settings, "MONITOR_ACTIVITE", {}).items():
        modele = apps.get_model(chemin)
        champ = _champ(modele, "created_at", "date_joined", "created", "date")
        activite.append({"nom": nom, "total": modele._default_manager.count(),
                         **(modele._default_manager.aggregate(**_depuis(champ, maintenant)) if champ else {})})
    admins = Q(is_superuser=True) | Q(is_staff=True) if _champ(User, "is_staff") else Q(is_superuser=True)
    return {"utilisateurs": utilisateurs, "activite": activite, "paiements": _paiements(maintenant), "django": django.get_version(),
            "administrateurs": User._default_manager.filter(admins, is_active=True).count()}


@require_GET
def monitor_stats(request):
    cle = os.environ.get("MONITOR_CLE", "")
    recue = request.headers.get("Authorization", "").removeprefix("Bearer ")
    if len(cle) < 32 or not hmac.compare_digest(recue.encode(), cle.encode()):
        raise Http404
    reponse = JsonResponse(cache.get_or_set("monitor_stats", _calculer, 60))
    reponse["Cache-Control"] = "no-store"
    return reponse
