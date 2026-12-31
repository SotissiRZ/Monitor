"""Modèle des e-mails : chaque fonction rend (sujet, texte simple, page HTML).

Tableaux et styles en ligne, car les messageries ignorent les feuilles de style et le SVG.
Tout texte passe par `_t` : un nom de site ou un message d'erreur peut contenir du code.
"""
import html
import time
from urllib.parse import quote

from .config import ADRESSE_PUBLIQUE

MOTS = {"info": "Information", "moyenne": "À surveiller", "haute": "Important", "critique": "Urgent", "fin": "Réglé"}
ICONES = {"info": "🔵", "moyenne": "🟡", "haute": "🟠", "critique": "🔴", "fin": "✅"}
# (bandeau et étiquette, fond de l'étiquette) : texte foncé lisible sur fond clair
COULEURS = {"info": ("#1b64be", "#e8f0fb"), "moyenne": ("#8a5a00", "#fff3d6"), "haute": ("#b0440f", "#fdebe1"),
            "critique": ("#b9202c", "#fde8e9"), "fin": ("#0a7a1a", "#e3f6e6")}
POLICE = "font-family:Segoe UI,Roboto,Helvetica,Arial,sans-serif"


def duree(s):
    return f"{s // 60} min" if s < 3600 else f"{s // 3600} h {s % 3600 // 60:02d}" if s < 86400 else f"{s // 86400} j {s % 86400 // 3600} h"


def _t(texte):
    return html.escape(str(texte)).replace("\n", "<br>")


def _heure(ts):
    return time.strftime("%d/%m à %H h %M (GMT)", time.gmtime(ts))


def _bouton(lien, mot):
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" style="margin-top:22px"><tr><td bgcolor="#1b64be" style="border-radius:8px">'
            f'<a href="{html.escape(lien)}" style="display:inline-block;padding:13px 24px;{POLICE};font-size:15px;font-weight:600;color:#ffffff;'
            f'text-decoration:none">{_t(mot)}</a></td></tr></table>')


def _carte(contenu, couleur="#1b64be"):
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-bottom:16px"><tr>'
            f'<td bgcolor="#ffffff" style="background:#ffffff;border:1px solid #e2e7ee;border-top:4px solid {couleur};border-radius:10px;'
            f'padding:24px;{POLICE};font-size:15px;line-height:1.55;color:#131a24">{contenu}</td></tr></table>')


def _page(apercu, cartes, pied):
    logo = f'<img src="{ADRESSE_PUBLIQUE}/logo.png" width="36" height="36" alt="" style="display:block;border:0;border-radius:8px">'
    return (
        '<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light"><title>Monitor</title></head><body style="margin:0;padding:0;background:#f3f5f8">'
        f'<div style="display:none;max-height:0;overflow:hidden;opacity:0">{_t(apercu)}</div>'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="#f3f5f8"><tr><td align="center" style="padding:24px 12px">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px"><tr><td align="left">'
        f'<table role="presentation" cellpadding="0" cellspacing="0" style="margin-bottom:16px"><tr><td>{logo}</td>'
        f'<td style="padding-left:10px;{POLICE};font-size:20px;font-weight:700;color:#131a24">Monitor</td></tr></table>'
        f'{"".join(cartes)}<p style="margin:8px 0 0;{POLICE};font-size:13px;line-height:1.5;color:#5b6675">{pied}</p>'
        '</td></tr></table></td></tr></table></body></html>')


def _titre(texte):
    return f'<h1 style="margin:0 0 12px;font-size:21px;line-height:1.3;color:#131a24">{_t(texte)}</h1>'


def _rubrique(nom, texte, fond=""):
    boite = f"background:{fond};border-radius:8px;padding:14px 16px;" if fond else ""
    return (f'<div style="margin-top:16px;{boite}"><div style="font-size:13px;font-weight:700;color:#5b6675;margin-bottom:3px">{_t(nom)}</div>'
            f'{_t(texte)}</div>')


def _alerte(a):
    """Une alerte : (texte simple, carte HTML)."""
    fini = a["a_envoyer"] == "fin"
    etat = "fin" if fini else a["gravite"]
    couleur, fond = COULEURS[etat]
    mot = MOTS[etat] + (" · rappel" if a["a_envoyer"] == "rappel" else "")
    probleme = a["titre"].removeprefix(f"{a['nom']} : ")
    probleme = probleme[:1].upper() + probleme[1:]
    tete = (f'<span style="display:inline-block;padding:4px 11px;border-radius:99px;background:{fond};color:{couleur};font-size:13px;font-weight:700">'
            f'{_t(mot)}</span><div style="margin:14px 0 2px;font-size:14px;font-weight:600;color:#5b6675">{_t(a["nom"])}</div>{_titre("C'est réglé" if fini else probleme)}')
    titre = f"{ICONES[etat]} {mot.upper()}\n{a['nom']} : {probleme}"
    if fini:
        bilan = f"Le problème « {probleme} » est terminé. Il a duré {duree(a['fin'] - a['debut'])}."
        suite = "Vous n'avez rien à faire."
        return f"{titre}\n\n{bilan} {suite}", _carte(f"{tete}<div>{_t(bilan)}<br>{_t(suite)}</div>", couleur)
    lien = f"{ADRESSE_PUBLIQUE}/#/resoudre/{a['plateforme']}/{quote(a['cle'], safe='')}"
    debut = _heure(a["debut"])
    texte = f"{titre}\n\nCe qui se passe :\n{a['detail']}\n\nÀ faire :\n{a['action']}\n\nDepuis le {debut}\nLes étapes : {lien}"
    return texte, _carte(tete + _rubrique("Ce qui se passe", a["detail"]) + _rubrique("À faire", a["action"], "#f3f5f8")
                         + _bouton(lien, "Voir les étapes")
                         + f'<div style="margin-top:16px;font-size:13px;color:#5b6675">Depuis le {_t(debut)}</div>', couleur)


def alertes(attente):
    """Toutes les alertes d'un compte, la plus grave en premier."""
    a, n = attente[0], len(attente)
    mot = MOTS["fin" if a["a_envoyer"] == "fin" else a["gravite"]]
    sujet = f"{mot} · {a['titre']}" + (f" (et {n - 1} autre{'s' if n > 2 else ''})" if n > 1 else "")
    textes, cartes = zip(*map(_alerte, attente), strict=True)
    reglages = f"{ADRESSE_PUBLIQUE}/#/reglages"
    pied = (f'Vous recevez cet e-mail car Monitor surveille vos sites.<br><a href="{ADRESSE_PUBLIQUE}" style="color:#1b64be">Ouvrir Monitor</a>'
            f' &nbsp;·&nbsp; <a href="{reglages}" style="color:#1b64be">Arrêter ces e-mails</a>')
    texte = "\n\n----------\n\n".join(textes) + f"\n\n----------\n\nOuvrir Monitor : {ADRESSE_PUBLIQUE}\nArrêter ces e-mails : {reglages}"
    return sujet, texte, _page("Vous n'avez rien à faire." if a["a_envoyer"] == "fin" else a["action"], cartes, pied)


def lien_compte(lien, existe):
    sujet = "Choisissez un nouveau mot de passe" if existe else "Bienvenue sur Monitor : terminez votre inscription"
    titre = "Choisissez un nouveau mot de passe" if existe else "Bienvenue sur Monitor"
    but = "Cliquez sur le bouton pour choisir votre nouveau mot de passe." if existe else "Il ne reste qu'une étape pour créer votre compte."
    mot = "Choisir mon mot de passe" if existe else "Terminer mon inscription"
    regle = "Ce lien est valable 2 heures et ne sert qu'une fois."
    ignorer = "Si vous n'avez rien demandé, ignorez ce message."
    carte = _carte(f'{_titre(titre)}<div>Bonjour,<br>{_t(but)}</div>{_bouton(lien, mot)}<div style="margin-top:20px;font-size:13px;color:#5b6675">{_t(regle)}'
                   f'<br>Le bouton ne marche pas ? Copiez cette adresse dans votre navigateur :<br>'
                   f'<a href="{html.escape(lien)}" style="color:#1b64be;word-break:break-all">{_t(lien)}</a></div>')
    return sujet, f"Bonjour,\n\n{but}\n\n{mot} :\n{lien}\n\n{regle} {ignorer}", _page(but, [carte], _t(ignorer))


def essai():
    phrase = "Vos alertes arrivent bien à cette adresse."
    suite = "Monitor vous écrira ici dès qu'un de vos sites aura un problème, puis quand il sera réglé."
    carte = _carte(f"{_titre('Tout fonctionne')}<div>{_t(phrase)}<br>{_t(suite)}</div>{_bouton(ADRESSE_PUBLIQUE, 'Ouvrir Monitor')}", COULEURS["fin"][0])
    return "Essai réussi · Monitor", f"✅ TOUT FONCTIONNE\n\n{phrase}\n{suite}\n\n{ADRESSE_PUBLIQUE}", \
        _page(phrase, [carte], "Vous avez demandé cet essai depuis les réglages de Monitor.")
