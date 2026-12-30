"""Règles, cycle de vie des alertes et notifications.

`evaluer` rend des couples (clé, anomalie ou None). None ferme l'alerte ; une clé absente veut dire
« je ne sais pas » et laisse l'alerte telle quelle, pour ne jamais annoncer un faux rétablissement.
"""
import html
import statistics
import time
from collections import Counter
from urllib.parse import urlsplit

import httpx

from . import plateformes
from .config import SEUILS, env
from .securite import bilan

NIVEAUX = {"info": 0, "moyenne": 1, "haute": 2, "critique": 3}
ICONES = {"info": "🔵", "moyenne": "🟡", "haute": "🟠", "critique": "🔴"}
RAPPEL = 3600


def anomalie(p, gravite, titre, detail, action):
    return {"plateforme": p["id"], "gravite": gravite, "titre": f"{p['nom']} : {titre}", "detail": detail, "action": action}


def _mediane(base, cible, depuis):
    v = [r["ms"] for r in base.lire("SELECT ms FROM mesures WHERE cible=? AND ok=1 AND ts>?", cible, depuis)]
    return (statistics.median(v), len(v)) if v else (0, 0)


def _reference(base, cible, maintenant):
    """Temps de réponse habituel sur 7 jours, recalculé toutes les heures."""
    cache = base.etat("reference:" + cible)
    if not cache or maintenant - cache["ts"] > 3600:
        m, n = _mediane(base, cible, maintenant - 7 * 86400)
        cache = {"ts": maintenant, "ms": m if n >= 1000 else 0}
        base.poser("reference:" + cible, cache)
    return cache["ms"]


def _disponibilite(base, maintenant):
    for cible, p, genre, reglages in plateformes.cibles(base):
        nom = "le site" if genre == "site" else "l'API"
        n = SEUILS["echecs_avant_alerte"]
        derniers = base.lire("SELECT ok, detail FROM mesures WHERE cible=? AND ts>? ORDER BY ts DESC LIMIT ?",
                             cible, maintenant - 600, n)
        if derniers and derniers[0]["ok"]:
            yield f"panne:{cible}", None
            bloque = len(derniers) == n and all(d["ok"] and d["detail"] for d in derniers)
            if bloque or not derniers[0]["detail"]:
                yield f"filtre:{cible}", anomalie(
                    p, "moyenne", f"{nom} n'est plus contrôlé", f"La protection anti-robots de l'hébergeur arrête Monitor — {reglages['url']}. "
                    "Les visiteurs passent sans doute, mais une vraie panne ne serait pas vue ici.",
                    "Ouvrir le site dans un navigateur pour vérifier. Si cela dure, "
                    "autoriser Monitor dans le pare-feu de l'hébergeur (Vercel : Firewall, règle Bypass).") if bloque else None
        elif len(derniers) == n and not any(d["ok"] for d in derniers):
            yield f"panne:{cible}", anomalie(
                p, "critique", f"{nom} ne répond plus", derniers[0]["detail"] + f" — {reglages['url']}",
                "Chez l'hébergeur, vérifier le dernier déploiement et ses journaux. S'il est récent, revenir au précédent.")

        m, combien = _mediane(base, cible, maintenant - 600)
        if combien >= 8:
            ref = _reference(base, cible, maintenant)
            lent = m > SEUILS["lenteur_ms"] or (ref and m > 1000 and m > ref * SEUILS["lenteur_facteur"])
            yield f"lenteur:{cible}", anomalie(
                p, "moyenne", f"{nom} est lent", f"{m / 1000:.1f} s de médiane sur 10 min" + (f", contre {ref / 1000:.1f} s d'habitude" if ref else ""),
                "Regarder le processeur et la mémoire du service, puis les requêtes lentes en base.") if lent else None

        suite = [r["ok"] for r in base.lire("SELECT ok FROM mesures WHERE cible=? AND ts>? ORDER BY ts", cible, maintenant - 3600)]
        chutes = sum(1 for a, b in zip(suite, suite[1:], strict=False) if a and not b)
        yield f"instable:{cible}", anomalie(
            p, "haute", f"{nom} est instable", f"{chutes} coupures en une heure",
            "Chercher des redémarrages en boucle chez l'hébergeur (mémoire saturée, plantage au démarrage).") if chutes >= 3 else None


def _hygiene(base):
    for p in plateformes.lister(base):
        pid = p["id"]
        for genre in ("site", "api"):
            j = base.etat(f"certificat:{pid}:{genre}")
            if j is not None:
                yield f"certificat:{pid}:{genre}", anomalie(
                    p, "critique" if j <= 3 else "haute", f"certificat HTTPS ({genre}) expire dans {j} j", p[genre]["url"],
                    "Le renouvellement automatique a échoué : chez l'hébergeur, vérifier le domaine et l'enregistrement DNS.",
                ) if j <= SEUILS["certificat_jours"] else None
        j = base.etat(f"domaine:{pid}")
        if j is not None:
            yield f"domaine:{pid}", anomalie(
                p, "critique" if j <= 7 else "moyenne", f"le domaine expire dans {j} j", urlsplit(p["site"]["url"]).hostname,
                "Renouveler le domaine chez le bureau d'enregistrement et activer le renouvellement automatique.",
            ) if j <= SEUILS["domaine_jours"] else None
        for c in bilan(base, p)["controles"]:
            if c["id"] in ("certificat", "domaine") or c["ton"] == "inconnu":
                continue  # déjà signalé plus haut, ou rien à conclure
            yield f"securite:{c['id']}:{pid}", anomalie(
                p, c["ton"], f"sécurité, {c['nom'][0].lower()}{c['nom'][1:]} : {c['court'].lower()}", c["texte"], c["corriger"],
            ) if c["ton"] in ("critique", "haute") else None


def _utilisateurs(base):
    for p in plateformes.lister(base):
        pid = p["id"]
        if not p["stats"]:
            continue
        source = base.etat(f"source_stats:{pid}", {"echecs": 0, "erreur": ""})
        yield f"source_stats:{pid}", anomalie(
            p, "moyenne", "données utilisateurs indisponibles", source["erreur"],
            "Vérifier que le connecteur est déployé sur le site et que la clé est la même des deux côtés.") if source["echecs"] >= 3 else None
        r = base.etat(f"stats:{pid}")
        if source["echecs"] or not r:
            continue

        n, cle = r["administrateurs"], f"admins:{pid}"
        if n is not None:
            connus = base.etat(cle)
            vu = base.un("SELECT acquittee FROM alertes WHERE cle=? AND fin IS NULL", cle)
            if connus is None or n < connus or vu:  # « Je m'en occupe » vaut accord pour le nouveau compte
                base.poser(cle, n)
                connus = n
            yield cle, anomalie(
                p, "haute", "nouveau compte administrateur", f"{n} comptes administrateurs, contre {connus} auparavant",
                "Si vous ne l'avez pas créé, le désactiver, changer les mots de passe et chercher une intrusion. Sinon, cliquer sur « Je m'en occupe ».",
            ) if n > connus else None

        i = r["utilisateurs"]["inscrits"]
        if i:
            habituel = max(0, i["j30"] - i["h24"]) / 29
            yield f"inscriptions:{pid}", anomalie(
                p, "moyenne", "afflux inhabituel d'inscriptions", f"{i['h24']} en 24 h, contre {habituel:.0f} par jour d'habitude",
                "Bonne nouvelle si une campagne est en cours. Sinon, vérifier que ce ne sont pas des robots.",
            ) if i["h24"] >= SEUILS["inscriptions_min"] and i["h24"] >= SEUILS["inscriptions_facteur"] * habituel else None


def _railway(base, mem, maintenant):
    for p in plateformes.lister(base):
        pid = p["id"]
        if not p["jeton"]:
            continue
        source = base.etat(f"source:{pid}", {"echecs": 0, "erreur": ""})
        yield f"source:{pid}", anomalie(
            p, "moyenne", "collecte Railway en échec", source["erreur"],
            "Le jeton a peut-être été révoqué : en créer un nouveau et le saisir dans « Modifier ».") if source["echecs"] >= 3 else None
        if source["echecs"]:
            continue  # données périmées : ne rien conclure

        for s in base.etat(f"railway:{pid}", {"services": []})["services"]:
            if s["statut"] in ("CRASHED", "FAILED"):
                yield f"deploiement:{pid}:{s['nom']}", anomalie(
                    p, "haute", f"déploiement en échec ({s['nom']})", f"état Railway : {s['statut']}",
                    "Ouvrir les journaux du déploiement. Une version antérieure sert peut-être encore les visiteurs.")
            elif s["statut"] in ("SUCCESS", "SLEEPING"):
                yield f"deploiement:{pid}:{s['nom']}", None
            for nom, libelle, conseil in (
                ("cpu", "processeur", "Chercher une boucle ou un pic de trafic ; augmenter la limite si c'est durable."),
                ("memoire", "mémoire", "Risque de redémarrage brutal : réduire les workers ou augmenter la limite."),
                ("disque", "disque", "Une base pleine s'arrête : agrandir le volume ou purger maintenant."),
            ):
                v = s[nom]
                if v is not None:
                    yield f"{nom}:{pid}:{s['nom']}", anomalie(
                        p, "critique" if nom == "disque" and v >= 95 else "haute", f"{libelle} à {v:.0f} % ({s['nom']})", "", conseil,
                    ) if v >= SEUILS["ressource_pct"] else None

        t = {r["nom"]: r["n"] for r in base.lire(
            "SELECT nom, SUM(valeur) n FROM series WHERE plateforme=? AND service='' AND nom LIKE '_xx' AND ts>? GROUP BY nom", pid, maintenant - 630)}
        total, erreurs = sum(t.values()), t.get("5xx", 0)
        yield f"erreurs:{pid}", anomalie(
            p, "haute", "hausse des erreurs serveur", f"{erreurs:.0f} erreurs 5xx sur {total:.0f} requêtes en 10 min",
            "Consulter les journaux Railway ou Sentry ; revenir en arrière si un déploiement vient d'avoir lieu.",
        ) if erreurs >= 5 and 100 * erreurs / total >= SEUILS["erreurs_5xx_pct"] else None

        ev = mem.recents(pid)
        echecs = Counter(e[2] for e in ev if e[1] == "connexion")
        ip, n = (echecs.most_common(1) or [("", 0)])[0]
        massif = sum(echecs.values()) >= SEUILS["echecs_connexion_total"]
        yield f"connexions:{pid}", anomalie(
            p, "critique" if massif else "haute", "échecs de connexion anormaux",
            f"{sum(echecs.values())} échecs en 15 min depuis {len(echecs)} adresse(s) ; la plus active : {ip} ({n})",
            "Vérifier la limitation de tentatives et les comptes visés. Une même IP peut être celle du frontend : confirmer avant de bloquer.",
        ) if massif or n >= SEUILS["echecs_connexion_ip"] else None

        scans = Counter(e[2] for e in ev if e[1] == "scan")
        ip, n = (scans.most_common(1) or [("", 0)])[0]
        exemples = list(dict.fromkeys(e[3] for e in ev if e[1] == "scan" and e[2] == ip))[:3]
        yield f"scan:{pid}", anomalie(
            p, "moyenne", "recherche de failles en cours", f"{ip} a demandé {n} chemins sensibles en 15 min ({', '.join(exemples)})",
            "Courant sur Internet. Vérifier qu'aucun fichier sensible n'est exposé ; bloquer l'IP dans Cloudflare si cela dure.",
        ) if n >= SEUILS["scans_ip"] else None

        ip, n = (Counter(e[2] for e in ev).most_common(1) or [("", 0)])[0]
        yield f"flood:{pid}", anomalie(
            p, "haute", "trafic massif depuis une seule adresse", f"{ip} : {n} requêtes en 15 min",
            "Si l'adresse n'est pas celle de votre frontend, la limiter dans Cloudflare.") if n >= SEUILS["requetes_ip"] else None


def evaluer(base, mem, maintenant=None):
    maintenant = maintenant or int(time.time())
    yield from _disponibilite(base, maintenant)
    yield from _hygiene(base)
    yield from _railway(base, mem, maintenant)
    yield from _utilisateurs(base)


def appliquer(base, resultats, maintenant=None):
    maintenant = maintenant or int(time.time())
    ouvertes = {a["cle"]: a for a in base.lire("SELECT * FROM alertes WHERE fin IS NULL")}
    connues = {p["id"] for p in plateformes.lister(base)}
    for a in ouvertes.values():
        if a["plateforme"] not in connues:
            base.ecrire("UPDATE alertes SET fin=?, a_envoyer='' WHERE id=?", maintenant, a["id"])
    for cle, a in resultats:
        o = ouvertes.get(cle)
        if a and not o:
            base.ecrire(
                "INSERT INTO alertes(cle,plateforme,gravite,titre,detail,action,debut,a_envoyer) VALUES(?,?,?,?,?,?,?,?)",
                cle, a["plateforme"], a["gravite"], a["titre"], a["detail"], a["action"], maintenant,
                "" if a["gravite"] == "info" else "debut")
        elif a:
            pire = NIVEAUX[a["gravite"]] > NIVEAUX[o["gravite"]]
            rappel = a["gravite"] == "critique" and not o["acquittee"] and o["envoyee"] and maintenant - o["envoyee"] >= RAPPEL
            base.ecrire(
                "UPDATE alertes SET gravite=?, titre=?, detail=?, a_envoyer=?, acquittee=? WHERE id=?",
                a["gravite"], a["titre"], a["detail"],
                "debut" if pire else "rappel" if rappel else o["a_envoyer"], 0 if pire else o["acquittee"], o["id"])
        elif o:
            # Ne prévenir du retour à la normale que si l'ouverture a bien été envoyée.
            base.ecrire("UPDATE alertes SET fin=?, a_envoyer=? WHERE id=?", maintenant, "fin" if o["envoyee"] else "", o["id"])


def duree(s):
    return f"{s // 60} min" if s < 3600 else f"{s // 3600} h {s % 3600 // 60:02d}" if s < 86400 else f"{s // 86400} j {s % 86400 // 3600} h"


def message(a):
    if a["a_envoyer"] == "fin":
        return f"✅ RÉTABLI — {a['titre']} (durée : {duree(a['fin'] - a['debut'])})"
    tete = f"{ICONES[a['gravite']]} {a['gravite'].upper()}" + (" (rappel)" if a["a_envoyer"] == "rappel" else "")
    return f"{tete} — {a['titre']}\n{a['detail']}\n➡️ {a['action']}"


def destinataires():
    return [a.strip() for a in env("ALERTE_EMAIL_A").split(",") if a.strip()]


def email_configure():
    return bool(env("BREVO_API_KEY") and env("ALERTE_EMAIL_DE") and destinataires())


async def envoyer(sujet, texte):
    """Envoie par Brevo. Rend une chaîne vide si le message est accepté, sinon la raison du refus."""
    corps = {
        "sender": {"name": "Monitor", "email": env("ALERTE_EMAIL_DE")},
        "to": [{"email": a} for a in destinataires()],
        "subject": sujet[:150],
        "textContent": texte,
        "htmlContent": f"<div style='font:15px/1.5 sans-serif;white-space:pre-wrap'>{html.escape(texte)}</div>",
    }
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post("https://api.brevo.com/v3/smtp/email", headers={"api-key": env("BREVO_API_KEY")}, json=corps)
        if r.is_success:
            return ""
        raison = f"Brevo refuse l'envoi (HTTP {r.status_code}) : {str(r.json().get('message', ''))[:200]}"
    except httpx.HTTPError as e:
        raison = f"Brevo est injoignable ({type(e).__name__})"
    except (ValueError, AttributeError):
        raison = f"Brevo refuse l'envoi (HTTP {r.status_code})"
    print(f"[alerte] {raison}", flush=True)
    return raison


async def notifier(base, maintenant=None):
    """Envoie en un seul e-mail tout ce qui attend. En cas d'échec, nouvel essai au cycle suivant."""
    maintenant = maintenant or int(time.time())
    attente = base.lire("SELECT * FROM alertes WHERE a_envoyer<>'' ORDER BY debut")
    if not attente or not email_configure():
        return
    attente.sort(key=lambda a: (a["a_envoyer"] == "fin", -NIVEAUX[a["gravite"]]))
    premiere = attente[0]
    etat = "RÉTABLI" if premiere["a_envoyer"] == "fin" else premiere["gravite"].upper()
    sujet = f"[{etat}] {premiere['titre']}" + (f" (+{len(attente) - 1})" if len(attente) > 1 else "")
    erreur = await envoyer(sujet, "\n\n".join(message(a) for a in attente))
    base.poser("envoi", erreur)
    if not erreur:
        for a in attente:
            base.ecrire("UPDATE alertes SET a_envoyer='', envoyee=? WHERE id=?", maintenant, a["id"])
