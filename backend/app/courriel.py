"""E-mails de Monitor : chaque fonction rend (sujet, texte simple, page HTML), sans émoji.

La mise en page est dans `modeles/*.html` : tableaux et styles en ligne, car les messageries ignorent
les feuilles de style et le SVG. Tout texte y est protégé : un nom de site ou un message d'erreur peut
contenir du code. Seul un morceau déjà mis en page (`Html`) est inséré tel quel.
"""
import html
import time
from pathlib import Path
from string import Template
from urllib.parse import quote

from .config import ADRESSE_PUBLIQUE

MODELES = {f.stem: Template(f.read_text(encoding="utf-8").strip()) for f in (Path(__file__).parent / "modeles").glob("*.html")}
MOTS = {"info": "Information", "moyenne": "À surveiller", "haute": "Important", "critique": "Urgent", "fin": "Réglé"}
# (bandeau et texte de l'étiquette, fond de l'étiquette)
COULEURS = {"info": ("#1b64be", "#e8f0fb"), "moyenne": ("#8a5a00", "#fff3d6"), "haute": ("#b0440f", "#fdebe1"),
            "critique": ("#b9202c", "#fde8e9"), "fin": ("#0a7a1a", "#e3f6e6")}


class Html(str):
    """Morceau déjà mis en page."""


def _rendre(modele, **valeurs):
    return Html(MODELES[modele].substitute(
        {k: v if isinstance(v, Html) else html.escape(str(v)).replace("\n", "<br>") for k, v in valeurs.items()}))


def _page(apercu, cartes, pied):
    return _rendre("page", apercu=apercu, cartes=Html("\n".join(cartes)), pied=pied, adresse=ADRESSE_PUBLIQUE)


def duree(s):
    return f"{s // 60} min" if s < 3600 else f"{s // 3600} h {s % 3600 // 60:02d}" if s < 86400 else f"{s // 86400} j {s % 86400 // 3600} h"


def _alerte(a):
    """Une alerte : (texte simple, carte HTML)."""
    fini = a["a_envoyer"] == "fin"
    etat = "fin" if fini else a["gravite"]
    couleur, fond = COULEURS[etat]
    niveau = MOTS[etat] + (" · rappel" if a["a_envoyer"] == "rappel" else "")
    probleme = a["titre"].removeprefix(f"{a['nom']} : ")
    probleme = probleme[:1].upper() + probleme[1:]
    titre = "C'est réglé" if fini else probleme
    tete = f"{niveau.upper()}\n{a['nom']} : {titre}"
    if fini:
        contenu = f"Le problème « {probleme} » est terminé. Il a duré {duree(a['fin'] - a['debut'])}.\nVous n'avez rien à faire."
        texte = f"{tete}\n\n{contenu}"
    else:
        lien = f"{ADRESSE_PUBLIQUE}/#/resoudre/{a['plateforme']}/{quote(a['cle'], safe='')}"
        debut = time.strftime("%d/%m à %H h %M (GMT)", time.gmtime(a["debut"]))
        contenu = _rendre("alerte", detail=a["detail"], action=a["action"], debut=debut, bouton=_rendre("bouton", lien=lien, mot="Voir les étapes"))
        texte = f"{tete}\n\nCe qui se passe :\n{a['detail']}\n\nÀ faire :\n{a['action']}\n\nDepuis le {debut}\nLes étapes : {lien}"
    etiquette = _rendre("etiquette", niveau=niveau, site=a["nom"], couleur=couleur, fond=fond)
    return texte, _rendre("carte", couleur=couleur, etiquette=etiquette, titre=titre, contenu=contenu)


def alertes(attente):
    """Toutes les alertes d'un compte, la plus grave en premier."""
    a, n = attente[0], len(attente)
    fini = a["a_envoyer"] == "fin"
    sujet = f"{MOTS['fin' if fini else a['gravite']]} · {a['titre']}" + (f" (et {n - 1} autre{'s' if n > 2 else ''})" if n > 1 else "")
    textes, cartes = zip(*map(_alerte, attente), strict=True)
    texte = "\n\n----------\n\n".join([*textes, f"Ouvrir Monitor : {ADRESSE_PUBLIQUE}\nArrêter ces e-mails : {ADRESSE_PUBLIQUE}/#/reglages"])
    return sujet, texte, _page("Vous n'avez rien à faire." if fini else a["action"], cartes, _rendre("pied", adresse=ADRESSE_PUBLIQUE))


def lien_compte(lien, existe):
    titre = "Choisissez un nouveau mot de passe" if existe else "Bienvenue sur Monitor"
    sujet = titre if existe else f"{titre} : terminez votre inscription"
    but = "Cliquez sur le bouton pour choisir votre nouveau mot de passe." if existe else "Il ne reste qu'une étape pour créer votre compte."
    mot = "Choisir mon mot de passe" if existe else "Terminer mon inscription"
    regle = "Ce lien est valable 2 heures et ne sert qu'une fois."
    ignorer = "Si vous n'avez rien demandé, ignorez ce message."
    contenu = _rendre("lien", but=but, regle=regle, lien=lien, bouton=_rendre("bouton", lien=lien, mot=mot))
    carte = _rendre("carte", couleur=COULEURS["info"][0], etiquette="", titre=titre, contenu=contenu)
    return sujet, f"Bonjour,\n\n{but}\n\n{mot} :\n{lien}\n\n{regle} {ignorer}", _page(but, [carte], ignorer)


def essai():
    phrase = "Vos alertes arrivent bien à cette adresse."
    suite = "Voici à quoi ressemblera une alerte. Celle-ci est un exemple, pas un vrai problème."
    texte, exemple = _alerte({"a_envoyer": "debut", "gravite": "moyenne", "nom": "Exemple", "titre": "Exemple : le site est lent", "plateforme": "",
                              "cle": "", "detail": "Les pages s'ouvrent en 4 secondes, contre 1 seconde d'habitude.",
                              "action": "Attendez quelques minutes, puis regardez si le site redevient rapide.", "debut": int(time.time())})
    # Un exemple n'a pas d'étapes : son bouton mène à l'accueil.
    vide = f"{ADRESSE_PUBLIQUE}/#/resoudre//"
    texte, exemple = texte.replace(vide, ADRESSE_PUBLIQUE), Html(exemple.replace(vide, ADRESSE_PUBLIQUE))
    carte = _rendre("carte", couleur=COULEURS["fin"][0], etiquette="", titre="Tout fonctionne", contenu=f"{phrase}\n{suite}")
    return "Essai réussi · Monitor", f"TOUT FONCTIONNE\n\n{phrase}\n{suite}\n\n----------\n\n{texte}", \
        _page(phrase, [carte, exemple], "Vous avez demandé cet essai depuis les réglages de Monitor.")
