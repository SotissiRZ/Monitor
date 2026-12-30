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
        s = base.etat(f"securite:{pid}")
        if s:
            yield f"fuite:{pid}", anomalie(
                p, "critique", "fichier sensible accessible à tous", ", ".join(s["expose"]),
                "Bloquer l'accès immédiatement, puis changer TOUS les secrets que contient ce fichier.") if s["expose"] else None
            yield f"debug:{pid}", anomalie(
                p, "critique", "mode DEBUG actif en production", "Les pages d'erreur Django révèlent la configuration.",
                "Mettre DEBUG=False dans les variables Railway et redéployer.") if s["debug"] else None
            yield f"entetes:{pid}", anomalie(
                p, "info", "en-têtes de sécurité manquants", ", ".join(s["manquants"]),
                "Les ajouter dans headers() de next.config. ZinaFast et Discame peuvent servir de modèle.") if s["manquants"] else None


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


def canaux():
    return {
        "telegram": bool(env("TELEGRAM_BOT_TOKEN") and env("TELEGRAM_CHAT_ID")),
        "email": bool(env("RESEND_API_KEY") and env("ALERTE_EMAIL_A") and env("ALERTE_EMAIL_DE")),
    }


async def envoyer(sujet, texte):
    """Vrai si au moins un canal a accepté le message. Les erreurs ne citent jamais l'URL : elle contient le jeton."""
    actifs, reussi = canaux(), False
    async with httpx.AsyncClient(timeout=15) as c:
        envois = []
        if actifs["telegram"]:
            envois.append(("telegram", f"https://api.telegram.org/bot{env('TELEGRAM_BOT_TOKEN')}/sendMessage", {
                "json": {"chat_id": env("TELEGRAM_CHAT_ID"), "text": texte[:4000], "disable_web_page_preview": True}}))
        if actifs["email"]:
            envois.append(("email", "https://api.resend.com/emails", {
                "headers": {"Authorization": f"Bearer {env('RESEND_API_KEY')}"},
                "json": {"from": env("ALERTE_EMAIL_DE"), "to": [env("ALERTE_EMAIL_A")], "subject": sujet[:150],
                         "html": f"<pre style='font:14px sans-serif;white-space:pre-wrap'>{html.escape(texte)}</pre>"}}))
        for nom, url, args in envois:
            try:
                r = await c.post(url, **args)
                reussi |= r.is_success
                if not r.is_success:
                    print(f"[alerte] {nom} refuse le message : HTTP {r.status_code}", flush=True)
            except httpx.HTTPError as e:
                print(f"[alerte] {nom} injoignable : {type(e).__name__}", flush=True)
    return reussi


async def notifier(base, maintenant=None):
    """Envoie en un seul message tout ce qui attend. En cas d'échec, nouvel essai au cycle suivant."""
    maintenant = maintenant or int(time.time())
    attente = base.lire("SELECT * FROM alertes WHERE a_envoyer<>'' ORDER BY debut")
    if not attente or not any(canaux().values()):
        return
    attente.sort(key=lambda a: -NIVEAUX[a["gravite"]])
    sujet = attente[0]["titre"] if len(attente) == 1 else f"{len(attente)} alertes ZSR-TechNum"
    if await envoyer(sujet, "\n\n".join(message(a) for a in attente)):
        for a in attente:
            base.ecrire("UPDATE alertes SET a_envoyer='', envoyee=? WHERE id=?", maintenant, a["id"])
