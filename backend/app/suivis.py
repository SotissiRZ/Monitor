"""Suivis ajoutés à la main sur un site : pages importantes, tâches automatiques et date du nom de domaine."""
import secrets
import time
from datetime import date
from urllib.parse import urljoin

from . import plateformes
from .sondes import HEBERGEURS
from .visites import hote

PAGES_MAX = 10
TACHES_MAX = 10
# Fréquence attendue d'une tâche et retard toléré avant d'alerter, en secondes.
FREQUENCES = {"heure": (3600, 1800), "jour": (86400, 3 * 3600), "semaine": (7 * 86400, 86400), "mois": (31 * 86400, 2 * 86400)}


# ---------- Pages importantes ----------

def pages(base, pid=None):
    return base.lire("SELECT * FROM parcours" + (" WHERE plateforme=?" if pid else "") + " ORDER BY rowid", *([pid] if pid else []))


def cible(page):
    return f"{page['plateforme']}:p-{page['id']}"


def adresse(p, saisie):
    """« /connexion » suffit : on complète avec l'adresse du site."""
    saisie = saisie.strip()
    return urljoin(p["site"]["url"], saisie) if saisie.startswith("/") else saisie


def ajouter_page(base, pid, nom, url, attendu):
    existantes = pages(base, pid)
    if len(existantes) >= PAGES_MAX:
        raise ValueError(f"Vous suivez déjà {PAGES_MAX} pages sur ce site, le maximum.")
    if any(x["url"] == url and x["attendu"] == attendu for x in existantes):
        raise ValueError("Cette page est déjà suivie.")
    page = {"id": secrets.token_hex(4), "plateforme": pid}
    base.ecrire("INSERT INTO parcours(id,plateforme,nom,url,attendu) VALUES(?,?,?,?,?)", page["id"], pid, nom, url, attendu)
    return page


def retirer_page(base, pid, ident):
    c = f"{pid}:p-{ident}"
    base.ecrire("DELETE FROM parcours WHERE id=? AND plateforme=?", ident, pid)
    base.ecrire("DELETE FROM mesures WHERE cible=?", c)
    base.ecrire("DELETE FROM alertes WHERE cle=? AND plateforme=? AND fin IS NULL", f"panne:{c}", pid)


# ---------- Tâches automatiques ----------

def taches(base, pid=None):
    return base.lire("SELECT * FROM taches" + (" WHERE plateforme=?" if pid else "") + " ORDER BY rowid", *([pid] if pid else []))


def ajouter_tache(base, pid, nom, frequence):
    if len(taches(base, pid)) >= TACHES_MAX:
        raise ValueError(f"Vous suivez déjà {TACHES_MAX} tâches sur ce site, le maximum.")
    ident = secrets.token_hex(4)
    base.ecrire("INSERT INTO taches(id,plateforme,nom,frequence,jeton) VALUES(?,?,?,?,?)", ident, pid, nom, frequence, secrets.token_urlsafe(24))
    return ident


def retirer_tache(base, pid, ident):
    base.ecrire("DELETE FROM taches WHERE id=? AND plateforme=?", ident, pid)
    base.ecrire("DELETE FROM alertes WHERE cle=? AND plateforme=? AND fin IS NULL", f"tache:{ident}", pid)


def signaler(base, jeton, reussie):
    base.ecrire("UPDATE taches SET dernier=?, reussie=? WHERE jeton=?", int(time.time()), reussie, jeton)


def situation(tache, maintenant=None):
    """attente (aucun signal reçu), ok, echec ou retard."""
    if not tache["dernier"]:
        return "attente"
    if not tache["reussie"]:
        return "echec"
    return "retard" if (maintenant or time.time()) - tache["dernier"] > sum(FREQUENCES[tache["frequence"]]) else "ok"


# ---------- Nom de domaine ----------

def _parents(a, b):
    a, b = hote(a), hote(b)
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def lire_echeance(texte):
    if not texte:
        return ""
    try:
        d = date.fromisoformat(texte)
    except ValueError:
        raise ValueError("Cette date ne semble pas correcte.") from None
    if not 0 <= (d - date.today()).days <= 3660:
        raise ValueError("Indiquez une date à venir, dans les 10 prochaines années.")
    return d.isoformat()


def poser_echeance(base, p, echeance):
    """La même date vaut pour tous les sites du compte sous ce domaine (sirago.bf et admin.sirago.bf)."""
    concernes = [x for x in plateformes.lister(base, p["proprietaire"]) if _parents(x["site"]["url"], p["site"]["url"])]
    for x in concernes:
        base.ecrire("UPDATE plateformes SET echeance=? WHERE id=?", echeance, x["id"])
    return [x["nom"] for x in concernes]


def date_a_saisir(base, p):
    """Le domaine a déjà été cherché, sans date trouvée. Une adresse prêtée par un hébergeur n'expire pas."""
    return base.etat(f"domaine:{p['id']}") is None and base.etat(f"controles:{p['id']}") is not None and not hote(p["site"]["url"]).endswith(HEBERGEURS)


def supprimer(base, pid):
    base.ecrire("DELETE FROM mesures WHERE cible IN (SELECT plateforme || ':p-' || id FROM parcours WHERE plateforme=?)", pid)
    for table in ("parcours", "taches"):
        base.ecrire(f"DELETE FROM {table} WHERE plateforme=?", pid)
