"""Règles, cycle de vie des alertes et notifications.

`evaluer` rend des couples (clé, anomalie ou None). None ferme l'alerte ; une clé absente veut dire
« je ne sais pas » et laisse l'alerte telle quelle, pour ne jamais annoncer un faux rétablissement.
"""
import html
import statistics
import time
from collections import Counter
from urllib.parse import quote, urlsplit

import httpx

from . import flux, plateformes, suivis
from .config import ADRESSE_PUBLIQUE, SEUILS, env
from .securite import bilan

NIVEAUX = {"info": 0, "moyenne": 1, "haute": 2, "critique": 3}
ICONES = {"info": "🔵", "moyenne": "🟡", "haute": "🟠", "critique": "🔴"}
RAPPEL = 3600
MOTS = {"info": "INFO", "moyenne": "À SURVEILLER", "haute": "IMPORTANT", "critique": "URGENT"}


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
        nom = "le site" if genre == "site" else "le serveur"
        n = SEUILS["echecs_avant_alerte"]
        derniers = base.lire("SELECT ok, detail FROM mesures WHERE cible=? AND ts>? ORDER BY ts DESC LIMIT ?",
                             cible, maintenant - 600, n)
        if derniers and derniers[0]["ok"]:
            yield f"panne:{cible}", None
            bloque = len(derniers) == n and all(d["ok"] and d["detail"] for d in derniers)
            if bloque or not derniers[0]["detail"]:
                yield f"filtre:{cible}", anomalie(
                    p, "moyenne", f"{nom} n'est plus vérifié", f"La protection anti-robots de l'hébergeur bloque Monitor ({reglages['url']}). "
                    "Vos visiteurs passent sans doute, mais une vraie panne ne serait pas vue ici.",
                    "Ouvrez le site pour vérifier qu'il s'affiche. Si cela dure, demandez à votre hébergeur d'autoriser Monitor.") if bloque else None
        elif len(derniers) == n and not any(d["ok"] for d in derniers):
            yield f"panne:{cible}", anomalie(
                p, "critique", f"{nom} ne répond plus", f"{derniers[0]['detail']} — {reglages['url']}",
                "Ouvrez le site pour confirmer, puis contactez votre hébergeur ou votre développeur. "
                "Si le site vient d'être modifié, revenez à la version précédente.")

        m, combien = _mediane(base, cible, maintenant - 600)
        if combien >= 8:
            ref = _reference(base, cible, maintenant)
            lent = m > SEUILS["lenteur_ms"] or (ref and m > 1000 and m > ref * SEUILS["lenteur_facteur"])
            yield f"lenteur:{cible}", anomalie(
                p, "moyenne", f"{nom} est lent", f"Il met {m / 1000:.1f} s à répondre depuis 10 min".replace(".", ",")
                + (f", contre {ref / 1000:.1f} s d'habitude".replace(".", ",") if ref else ""),
                "Si cela dure, demandez à votre hébergeur si le serveur est surchargé.") if lent else None

        suite = [r["ok"] for r in base.lire("SELECT ok FROM mesures WHERE cible=? AND ts>? ORDER BY ts", cible, maintenant - 3600)]
        chutes = sum(1 for a, b in zip(suite, suite[1:], strict=False) if a and not b)
        yield f"instable:{cible}", anomalie(
            p, "haute", f"{nom} est instable", f"{chutes} coupures en une heure",
            "Le serveur redémarre peut-être sans arrêt : signalez-le à votre hébergeur ou à votre développeur.") if chutes >= 3 else None


def _pages(base):
    """Pages importantes. Si le site entier est en panne ou n'est plus vérifiable, son alerte suffit."""
    sites = {p["id"]: p for p in plateformes.lister(base)}
    n = SEUILS["echecs_avant_alerte"]
    for page in suivis.pages(base):
        p, cible = sites[page["plateforme"]], suivis.cible(page)
        derniers = base.lire("SELECT ts, ok, detail FROM mesures WHERE cible=? ORDER BY ts DESC LIMIT ?", cible, n)
        if derniers and derniers[0]["ok"]:
            if not derniers[0]["detail"]:  # arrêté par un anti-robots : on ne sait pas
                yield f"panne:{cible}", None
        elif len(derniers) == n and not any(d["ok"] for d in derniers):
            accueil = base.lire("SELECT ok, detail FROM mesures WHERE cible=? AND ts>=? ORDER BY ts DESC LIMIT 1", f"{p['id']}:site", derniers[0]["ts"])
            if accueil and accueil[0]["ok"] and not accueil[0]["detail"]:
                yield f"panne:{cible}", anomalie(
                    p, "haute", f"la page « {page['nom']} » ne marche plus", f"{derniers[0]['detail']} — {page['url']}",
                    "Le reste du site répond. Ouvrez cette page pour confirmer, puis prévenez votre développeur.")


def _taches(base, maintenant):
    sites = {p["id"]: p for p in plateformes.lister(base)}
    for t in suivis.taches(base):
        etat = suivis.situation(t, maintenant)
        if etat == "attente":
            continue
        ecoule = maintenant - t["dernier"]
        depuis = f"il y a {duree(ecoule)}" if ecoule >= 60 else "à l'instant"
        titre, detail = ((f"« {t['nom']} » a échoué", f"La tâche a signalé un échec {depuis}.") if etat == "echec"
                         else (f"« {t['nom']} » ne donne plus signe de vie", f"Dernier signal reçu {depuis}."))
        yield f"tache:{t['id']}", anomalie(
            sites[t["plateforme"]], "haute", titre, detail,
            "Vérifiez que cette tâche tourne toujours et relancez-la. Si c'est une sauvegarde, faites-en une à la main sans attendre.",
        ) if etat != "ok" else None


def _hygiene(base):
    for p in plateformes.lister(base):
        pid = p["id"]
        for genre in ("site", "api"):
            j = base.etat(f"certificat:{pid}:{genre}")
            if j is not None:
                yield f"certificat:{pid}:{genre}", anomalie(
                    p, "critique" if j <= 3 else "haute", f"le certificat du cadenas expire dans {j} j",
                    f"Passé ce délai, vos visiteurs verront un message de danger — {p[genre]['url']}",
                    "Il devrait se renouveler tout seul : demandez à votre hébergeur pourquoi ce n'est pas le cas.",
                ) if j <= SEUILS["certificat_jours"] else None
        j = plateformes.jours_domaine(base, p)
        if j is not None:
            yield f"domaine:{pid}", anomalie(
                p, "critique" if j <= 7 else "moyenne", f"le nom de domaine expire dans {j} j" if j >= 0 else "le nom de domaine a peut-être expiré",
                f"Sans renouvellement, {urlsplit(p['site']['url']).hostname} ne marchera plus et pourra être racheté.",
                "Renouvelez-le là où vous l'avez acheté et activez le renouvellement automatique."
                + (" Mettez ensuite la nouvelle date dans « Pages et tâches »." if base.etat(f"domaine:{pid}") is None else ""),
            ) if j <= SEUILS["domaine_jours"] else None
        for c in bilan(base, p)["controles"]:
            if c["id"] in ("certificat", "domaine") or c["ton"] == "inconnu":
                continue  # déjà signalé plus haut, ou rien à conclure
            yield f"securite:{c['id']}:{pid}", anomalie(
                p, c["ton"], f"sécurité, {c['nom'][0].lower()}{c['nom'][1:]} : {c['court'].lower()}", c["texte"],
                c["corriger"] + (f" Détail technique : {t}." if (t := c.get("technique")) else ""),
            ) if c["ton"] in ("critique", "haute") else None


def _utilisateurs(base):
    for p in plateformes.lister(base):
        pid = p["id"]
        if not p["stats"]:
            continue
        source = base.etat(f"source_stats:{pid}", {"echecs": 0, "erreur": ""})
        yield f"source_stats:{pid}", anomalie(
            p, "moyenne", "les chiffres des utilisateurs n'arrivent plus", source["erreur"],
            "Vérifiez que le connecteur est en ligne sur le site et que la clé est la même des deux côtés.") if source["echecs"] >= 3 else None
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
                "Si ce n'est pas vous, désactivez ce compte et changez vos mots de passe. Sinon, cliquez sur « Je m'en occupe ».",
            ) if n > connus else None

        i = r["utilisateurs"]["inscrits"]
        if i:
            habituel = max(0, i["j30"] - i["h24"]) / 29
            yield f"inscriptions:{pid}", anomalie(
                p, "moyenne", "afflux inhabituel d'inscriptions", f"{i['h24']} en 24 h, contre {habituel:.0f} par jour d'habitude",
                "Bonne nouvelle si vous faites de la publicité. Sinon, vérifiez que ce ne sont pas des robots.",
            ) if i["h24"] >= SEUILS["inscriptions_min"] and i["h24"] >= SEUILS["inscriptions_facteur"] * habituel else None


def _paiements(base):
    """Deux signes, comparés aux habitudes du site : des clients essaient sans succès, ou plus rien n'arrive."""
    for p in plateformes.lister(base):
        pid = p["id"]
        v = (base.etat(f"stats:{pid}") or {}).get("paiements")
        if not p["stats"] or not v or base.etat(f"source_stats:{pid}", {"echecs": 0})["echecs"]:
            continue
        cle, n, depuis = f"paiements:{pid}", v["clients_sans_succes"], duree(v["silence"])
        # Des clients renoncent chaque jour. On n'alerte que si une telle série d'échecs
        # arriverait par hasard moins d'une fois en dix mois (0,1 fois en 28 jours).
        reussite = (v["reussis"] + 1) / (v["essais"] + 2)
        echecs = n >= 3 and max(v["essais"], 10) * (1 - reussite) ** n <= 0.1
        if echecs or min(v["semaines"]) >= SEUILS["paiements_habituels"]:
            base.poser(cle, v["dernier"])
            bas, haut = min(v["semaines"]), max(v["semaines"])
            yield cle, anomalie(
                p, "critique", "les paiements ne passent plus", f"{n} clients ont essayé de payer depuis {depuis}, aucun n'a réussi",
                "Faites vous-même un petit achat pour vérifier. S'il échoue, contactez votre prestataire de paiement et prévenez vos clients.",
            ) if echecs else anomalie(
                p, "moyenne", "aucun paiement reçu, c'est inhabituel",
                f"Rien depuis {depuis}. Aux mêmes heures, les 4 dernières semaines : {f'de {bas} à {haut}' if haut > bas else bas} paiements",
                "C'est peut-être normal, par exemple après la fin d'une grosse vente. Dans le doute, faites un petit achat pour vérifier.")
        elif v["dernier"] > base.etat(cle, 0):
            yield cle, None  # seul un nouveau paiement réussi prouve que tout est rentré dans l'ordre


def _reseau(base, p, maintenant):
    """Attaques visibles dans le trafic : site inondé, données qui sortent, serveur détourné, base ouverte à tous."""
    pid = p["id"]

    def anormal(nom, minimum, facteur=1):
        """Jamais vu cette semaine, et de loin. Sans deux jours d'historique, on ne sait pas ce qui est normal."""
        n, plus_haut, heures = flux.record(base, pid, nom, maintenant, facteur)
        return n if heures >= 48 and n >= minimum and n > SEUILS["reseau_facteur"] * plus_haut else 0

    demandes, recu, envoye = anormal("trafic", SEUILS["demandes_15min"], 5), anormal("recu", SEUILS["reseau_mo"]), anormal("envoye", SEUILS["reseau_mo"])
    volume = f"{demandes:.0f} demandes" if demandes else f"{recu:.0f} Mo reçus"
    yield f"afflux:{pid}", anomalie(
        p, "haute", "un afflux inhabituel arrive sur le site", f"{volume} en 15 min, plus de {SEUILS['reseau_facteur']} fois le record de la semaine",
        "Avez-vous lancé une publicité ou une vente ? Sinon, c'est peut-être une attaque : ouvrez « Résoudre » pour la filtrer.") if demandes or recu else None
    # Beaucoup de visiteurs reçoivent beaucoup de pages : l'envoi n'est suspect que si les visites n'expliquent rien.
    yield f"sortie:{pid}", anomalie(
        p, "haute", "beaucoup de données sortent du site", f"{envoye:.0f} Mo envoyés en 15 min, plus de {SEUILS['reseau_facteur']} fois le record de la semaine",
        "Si ce n'est pas une sauvegarde ou un export que vous avez lancé, quelqu'un copie peut-être vos données.") if envoye and not demandes else None

    etat = base.etat(f"flux:{pid}")
    if not etat or maintenant - etat["ts"] > 1200:
        return  # lecture en panne : ne rien conclure, ni ouvrir ni fermer
    s = etat["suspects"]
    yield f"sortant:{pid}", anomalie(
        p, "critique" if any(x["genre"] == "minage" for x in s) else "haute", "le serveur a un comportement suspect", ". ".join(x["detail"] for x in s[:3]),
        "Un pirate se sert peut-être de votre serveur. Montrez ce message à votre développeur aujourd'hui.") if s else None
    bases = [x for x in etat["portes"] if x["base"]]
    yield f"base_ouverte:{pid}", anomalie(
        p, "moyenne", "la base de données est accessible depuis Internet", ", ".join(f"{x['service']} ({x['base']})" for x in bases),
        "Seul son mot de passe la protège. Fermez cet accès s'il ne sert pas.") if bases else None


def _railway(base, mem, maintenant):
    for p in plateformes.lister(base):
        pid = p["id"]
        if not p["jeton"]:
            continue
        source = base.etat(f"source:{pid}", {"echecs": 0, "erreur": ""})
        yield f"source:{pid}", anomalie(
            p, "moyenne", "les chiffres de visites n'arrivent plus", source["erreur"],
            "La clé Railway n'est peut-être plus valable : créez-en une nouvelle et saisissez-la dans « Modifier ».") if source["echecs"] >= 3 else None
        if source["echecs"]:
            continue  # données périmées : ne rien conclure

        for s in base.etat(f"railway:{pid}", {"services": []})["services"]:
            if s["statut"] in ("CRASHED", "FAILED"):
                yield f"deploiement:{pid}:{s['nom']}", anomalie(
                    p, "haute", f"la mise à jour du site a échoué ({s['nom']})", f"État donné par Railway : {s['statut']}",
                    "Ouvrez Railway pour lire l'erreur. L'ancienne version sert peut-être encore vos visiteurs.")
            elif s["statut"] in ("SUCCESS", "SLEEPING"):
                yield f"deploiement:{pid}:{s['nom']}", None
            for nom, libelle, conseil in (
                ("cpu", "puissance du serveur utilisée", "Le site risque de ralentir. Si cela dure, passez à une offre plus puissante."),
                ("memoire", "mémoire du serveur utilisée", "Le site risque de redémarrer. Si cela dure, passez à une offre plus grande."),
                ("disque", "espace de stockage utilisé", "Une fois plein, le site s'arrête : augmentez l'espace ou faites du tri maintenant."),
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
            p, "haute", "des visiteurs voient des erreurs", f"{erreurs:.0f} pages sur {total:.0f} ont échoué en 10 min",
            "Si le site vient d'être modifié, revenez à la version précédente. Sinon, prévenez votre développeur.",
        ) if erreurs >= 5 and 100 * erreurs / total >= SEUILS["erreurs_5xx_pct"] else None

        ev = mem.recents(pid)
        echecs = Counter(e[2] for e in ev if e[1] == "connexion")
        ip, n = (echecs.most_common(1) or [("", 0)])[0]
        massif = sum(echecs.values()) >= SEUILS["echecs_connexion_total"]
        yield f"connexions:{pid}", anomalie(
            p, "critique" if massif else "haute", "quelqu'un essaie de forcer des comptes",
            f"{sum(echecs.values())} connexions ratées en 15 min. Adresse la plus active : {ip} ({n} essais)",
            "Limitez le nombre d'essais de connexion et prévenez les personnes visées. Avant de bloquer une adresse, vérifiez que ce n'est pas celle de votre propre site.",
        ) if massif or n >= SEUILS["echecs_connexion_ip"] else None

        scans = Counter(e[2] for e in ev if e[1] == "scan")
        ip, n = (scans.most_common(1) or [("", 0)])[0]
        exemples = list(dict.fromkeys(e[3] for e in ev if e[1] == "scan" and e[2] == ip))[:3]
        yield f"scan:{pid}", anomalie(
            p, "moyenne", "un robot cherche des failles", f"{ip} a essayé {n} adresses sensibles en 15 min ({', '.join(exemples)})",
            "C'est courant sur Internet. Regardez dans « Sécurité » que rien n'est exposé.",
        ) if n >= SEUILS["scans_ip"] else None

        yield from _reseau(base, p, maintenant)
        ip, n = (Counter(e[2] for e in ev).most_common(1) or [("", 0)])[0]
        yield f"flood:{pid}", anomalie(
            p, "haute", "une seule adresse surcharge le site", f"{ip} : {n} demandes en 15 min",
            "Si ce n'est pas l'adresse de votre propre site, faites-la limiter par votre hébergeur.") if n >= SEUILS["requetes_ip"] else None


def evaluer(base, mem, maintenant=None):
    maintenant = maintenant or int(time.time())
    yield from _disponibilite(base, maintenant)
    yield from _pages(base)
    yield from _taches(base, maintenant)
    yield from _hygiene(base)
    yield from _railway(base, mem, maintenant)
    yield from _utilisateurs(base)
    yield from _paiements(base)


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
                "UPDATE alertes SET gravite=?, titre=?, detail=?, action=?, a_envoyer=?, acquittee=? WHERE id=?",
                a["gravite"], a["titre"], a["detail"], a["action"],
                "debut" if pire else "rappel" if rappel else o["a_envoyer"], 0 if pire else o["acquittee"], o["id"])
        elif o:
            # Ne prévenir du retour à la normale que si l'ouverture a bien été envoyée.
            base.ecrire("UPDATE alertes SET fin=?, a_envoyer=? WHERE id=?", maintenant, "fin" if o["envoyee"] else "", o["id"])


def duree(s):
    return f"{s // 60} min" if s < 3600 else f"{s // 3600} h {s % 3600 // 60:02d}" if s < 86400 else f"{s // 86400} j {s % 86400 // 3600} h"


def message(a):
    if a["a_envoyer"] == "fin":
        return f"✅ C'EST RÉGLÉ — {a['titre']} (durée : {duree(a['fin'] - a['debut'])})"
    tete = f"{ICONES[a['gravite']]} {MOTS[a['gravite']]}" + (" (rappel)" if a["a_envoyer"] == "rappel" else "")
    return f"{tete} — {a['titre']}\n{a['detail']}\n➡️ À faire : {a['action']}"\
        + (f"\n🔧 Les étapes : {ADRESSE_PUBLIQUE}/#/resoudre/{a['plateforme']}/{quote(a['cle'], safe='')}" if ADRESSE_PUBLIQUE else "")


def email_configure():
    return bool(env("BREVO_API_KEY") and env("ALERTE_EMAIL_DE") and ADRESSE_PUBLIQUE)


async def envoyer(sujet, texte, a):
    """Envoie par Brevo. Rend une chaîne vide si le message est accepté, sinon la raison du refus."""
    corps = {
        "sender": {"name": "Monitor", "email": env("ALERTE_EMAIL_DE")},
        "to": [{"email": a}],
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
    """Un seul e-mail par compte, avec tout ce qui attend. En cas d'échec, nouvel essai au cycle suivant."""
    maintenant = maintenant or int(time.time())
    if not email_configure():
        return
    base.ecrire("UPDATE alertes SET a_envoyer='' WHERE a_envoyer<>'' AND plateforme IN "
                "(SELECT p.id FROM plateformes p JOIN comptes c ON c.id=p.proprietaire WHERE c.alertes=0)")
    par_compte = {}
    for a in base.lire("SELECT a.*, c.id compte, c.email FROM alertes a JOIN plateformes p ON p.id=a.plateforme "
                       "JOIN comptes c ON c.id=p.proprietaire WHERE a.a_envoyer<>'' AND c.verifie=1 ORDER BY a.debut"):
        par_compte.setdefault((a["compte"], a["email"]), []).append(a)
    for (compte, email), attente in par_compte.items():
        attente.sort(key=lambda a: (a["a_envoyer"] == "fin", -NIVEAUX[a["gravite"]]))
        premiere = attente[0]
        etat = "RÉGLÉ" if premiere["a_envoyer"] == "fin" else MOTS[premiere["gravite"]]
        sujet = f"[{etat}] {premiere['titre']}" + (f" (+{len(attente) - 1})" if len(attente) > 1 else "")
        texte = "\n\n".join(message(a) for a in attente) + f"\n\nVoir le détail ou arrêter ces e-mails : {ADRESSE_PUBLIQUE}"
        erreur = await envoyer(sujet, texte, email)
        base.ecrire("UPDATE comptes SET envoi=? WHERE id=?", erreur, compte)
        if not erreur:
            for a in attente:
                base.ecrire("UPDATE alertes SET a_envoyer='', envoyee=? WHERE id=?", maintenant, a["id"])
