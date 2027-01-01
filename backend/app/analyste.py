"""Analyste de triage des attaques : transforme une alerte d'attaque (scan de failles, bourrage
de connexion) en un verdict clair, à partir des preuves que Monitor a DÉJÀ — les événements
récents (adresse, chemin, code HTTP) et le bilan de sécurité du site.

Le verdict vient des règles, jamais d'une supposition : on croise « qui sonde quoi » avec
« quelque chose est-il réellement exposé ». Exemple réel : un robot qui demande /.env et reçoit
un 200 n'a rien obtenu si l'audit confirme qu'aucun fichier n'est accessible (c'était le shell
HTML du site). Claude peut ensuite reformuler ce verdict et traiter les cas inconnus
(voir `narrer`), mais ne l'invente pas.

Chaque triage rend : categorie, confiance, titre, explication, action, gravite (ton suggéré),
preuves, source ("regles" ou "claude").
"""
import json
from collections import Counter

import httpx

from .config import SEUILS, env
from .securite import bilan

# Modèle court et économique pour reformuler un verdict ; surchargeable par variable d'environnement.
MODELE = env("ANALYSTE_MODELE") or "claude-haiku-5-5"
SYSTEME = (
    "Tu es l'analyste de sécurité de Monitor. Tu expliques à une personne non technique ce qu'une alerte "
    "signifie, calmement et sans jargon. Tu ne décides PAS du verdict : on te le donne, tu le reformules "
    "fidèlement, sans en changer la conclusion. Tu ne proposes aucune action et tu n'inventes aucun chiffre. "
    "Réponds en français, 2 à 3 phrases, sans formule d'introduction.")

# Contrôles d'audit qui prouvent qu'un vrai fichier/secret est accessible de l'extérieur.
EXPOSITION = {"fichiers", "cles", "diagnostic", "sources"}


def _triage(categorie, confiance, titre, explication, action, gravite, preuves):
    return {"categorie": categorie, "confiance": confiance, "titre": titre, "explication": explication,
            "action": action, "gravite": gravite, "preuves": preuves, "source": "regles"}


def _exposes(base, p):
    """Contrôles de sécurité qui signalent une vraie fuite (fichier, clé, page interne, code source)."""
    controles = bilan(base, p).get("controles") or []
    return [c for c in controles if c["id"] in EXPOSITION and c["ton"] in ("critique", "haute")]


def trier_scan(base, p, evenements):
    """Une IP demande des adresses sensibles. A-t-elle obtenu quelque chose de réel ?"""
    scans = [e for e in evenements if e[1] == "scan"]
    if not scans:
        return None
    par_ip = Counter(e[2] for e in scans)
    ip, n = par_ip.most_common(1)[0]
    chemins = list(dict.fromkeys(e[3] for e in scans if e[2] == ip))
    codes = {e[4] for e in scans if e[2] == ip}
    a_obtenu_200 = any(200 <= c < 300 for c in codes)
    preuves = {"ip": ip, "n": n, "ips_distinctes": len(par_ip), "exemples": chemins[:5], "codes": sorted(codes)}

    exposes = _exposes(base, p)
    if exposes:
        quoi = ", ".join(f"{c['nom'].lower()} ({c['court'].lower()})" for c in exposes)
        return _triage(
            "danger", "haute", "Un robot sonde vos failles, et quelque chose est réellement exposé",
            f"{ip} a demandé {n} adresses sensibles en 15 min. Or l'audit de sécurité signale une vraie fuite : {quoi}. "
            "Un robot qui tombe dessus peut récupérer des mots de passe ou des clés.",
            "À traiter aujourd'hui : ouvrez « Sécurité », corrigez les points en rouge, puis changez les clés et mots de passe concernés.",
            "critique", preuves)

    if a_obtenu_200:
        return _triage(
            "soft", "haute", "Robot sans succès, mais votre site répond 200 à des adresses qui n'existent pas",
            f"{ip} a essayé {n} adresses sensibles ({', '.join(chemins[:3])}). L'audit ne trouve aucun fichier exposé : "
            "ces réponses « 200 » sont la page du site, pas les vrais fichiers. Le robot n'a donc rien obtenu. "
            "Mais ce 200 au lieu d'un 404 trompe les robots (ils insistent) et gonfle vos alertes.",
            "Rien d'urgent, rien n'a fuité. Quand vous pourrez : demandez à votre développeur que les adresses inexistantes "
            "renvoient un vrai « 404 » (c'est ce qui a été corrigé sur ticket-roogo).",
            "info", preuves)

    return _triage(
        "benin", "haute", "Robot opportuniste, reparti les mains vides",
        f"{ip} a essayé {n} adresses sensibles en 15 min ({', '.join(chemins[:3])}). Toutes ont répondu « introuvable » : "
        "rien n'a été obtenu. C'est le bruit de fond permanent d'Internet — des robots testent tous les sites au hasard.",
        "Rien à faire. Jetez un œil à l'onglet « Sécurité » de temps en temps pour confirmer que rien n'est exposé.",
        "info", preuves)


def trier_connexion(base, p, evenements):
    """Des connexions échouent en série : bourrage de mots de passe (brute-force) ?"""
    echecs = [e for e in evenements if e[1] == "connexion"]
    if not echecs:
        return None
    par_ip = Counter(e[2] for e in echecs)
    ip, n = par_ip.most_common(1)[0]
    total = sum(par_ip.values())
    massif = total >= SEUILS["echecs_connexion_total"]
    preuves = {"ip": ip, "n": n, "total": total, "ips_distinctes": len(par_ip)}

    if massif and len(par_ip) > 5:
        titre = "Bourrage de connexions depuis plusieurs adresses"
        expl = (f"{total} connexions ratées en 15 min, réparties sur {len(par_ip)} adresses. "
                "C'est une attaque distribuée : quelqu'un essaie des mots de passe en masse.")
    elif n >= SEUILS["echecs_connexion_ip"]:
        titre = "Une adresse essaie de forcer des comptes"
        expl = (f"{ip} a raté {n} connexions en 15 min ({total} en tout). "
                "Une seule adresse aussi active cherche presque toujours à deviner un mot de passe.")
    else:
        return None

    return _triage(
        "bourrage", "moyenne", titre, expl + " Monitor voit les échecs, pas les réussites : vérifiez qu'aucun compte n'a cédé.",
        "Limitez le nombre d'essais de connexion et activez la double vérification pour les comptes sensibles. "
        "Avant de bloquer l'adresse, vérifiez que ce n'est pas celle de votre propre site (elle appelle parfois sa propre API).",
        "critique" if massif else "haute", preuves)


def trier(base, mem, p, cle):
    """Point d'entrée. `cle` est la clé de l'alerte ('scan:…' ou 'connexions:…').
    Rend un triage, ou None si l'alerte est hors du périmètre « attaques »."""
    genre = cle.split(":")[0]
    evenements = mem.recents(p["id"])
    if genre == "scan":
        return trier_scan(base, p, evenements)
    if genre == "connexions":
        return trier_connexion(base, p, evenements)
    return None


# ---------- Narration par Claude (facultative) ----------

def disponible():
    """Vrai si une clé API est configurée. Sans elle, le verdict déterministe s'affiche seul."""
    return bool(env("ANTHROPIC_API_KEY"))


async def narrer(verdict):
    """Reformule en français courant l'explication du verdict, via Claude. Rend le texte ou None
    (clé absente, erreur, réponse vide). N'envoie ni le nom du site ni aucune donnée personnelle :
    seulement le verdict et son explication technique, déjà montrés au propriétaire."""
    cle = env("ANTHROPIC_API_KEY")
    if not cle:
        return None
    message = (f"Reformule pour le propriétaire d'un site web, sans changer le verdict ni ajouter d'action.\n\n"
               f"Verdict : {verdict['titre']}\nÀ reformuler : {verdict['explication']}")
    corps = {"model": MODELE, "max_tokens": 300, "system": SYSTEME, "messages": [{"role": "user", "content": message}]}
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post("https://api.anthropic.com/v1/messages",
                             headers={"x-api-key": cle, "anthropic-version": "2023-06-01"}, json=corps)
        r.raise_for_status()
        texte = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text").strip()
        return texte or None
    except (httpx.HTTPError, ValueError, KeyError) as e:
        print(f"[analyste] narration impossible : {type(e).__name__}", flush=True)
        return None


async def enrichir(base):
    """Ajoute une narration de Claude aux alertes d'attaque qui n'en ont pas encore. Une seule tentative
    par alerte (le champ `recit` est posé dans tous les cas). Sans clé API, ne fait rien."""
    if not disponible():
        return
    for row in base.lire("SELECT id, analyse FROM alertes WHERE fin IS NULL AND analyse<>''"):
        try:
            v = json.loads(row["analyse"])
        except ValueError:
            continue
        if not isinstance(v, dict) or "recit" in v:
            continue  # pas un verdict, ou déjà tenté
        v["recit"] = await narrer(v)  # texte, ou None : marque la tentative pour ne pas la refaire
        base.ecrire("UPDATE alertes SET analyse=? WHERE id=?", json.dumps(v), row["id"])
