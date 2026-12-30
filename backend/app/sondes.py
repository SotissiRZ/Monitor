"""Contrôles faits de l'extérieur, comme un visiteur : aucun accès aux plateformes n'est nécessaire."""
import asyncio
import ssl
import time
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx

from .reseau import client, connecter, lire

TEMOINS = ("https://www.gstatic.com/generate_204", "https://one.one.one.one/")
# Sous-domaines prêtés par un hébergeur : leur échéance ne nous concerne pas.
HEBERGEURS = (".railway.app", ".vercel.app", ".netlify.app", ".pages.dev", ".onrender.com", ".herokuapp.com", ".github.io")


def filtre(r):
    """Vercel ou Cloudflare a répondu à la place du site par sa page anti-robots."""
    return "challenge" in (r.headers.get("x-vercel-mitigated"), r.headers.get("cf-mitigated"))


def _expliquer(code):
    """Le code reste entre parenthèses : inutile au visiteur, précieux pour qui répare."""
    if code == 404:
        return f"page introuvable (code {code})"
    if code in (401, 403, 429):
        return f"accès refusé par le site (code {code})"
    return f"erreur du serveur (code {code})" if code >= 500 else f"le site renvoie une erreur (code {code})"


async def controler(url, attendu=None):
    """Une visite complète (DNS + connexion + TLS + réponse)."""
    debut = time.perf_counter()
    code, detail, bloque = 0, "", False
    try:
        async with asyncio.timeout(20):
            async with client(follow_redirects=True) as c:
                r, corps = await lire(c, url, 2_000_000)
        code = r.status_code
        bloque = filtre(r)
        if bloque:
            detail = "vérification arrêtée par la protection anti-robots de l'hébergeur"
        elif code >= 400:
            detail = _expliquer(code)
        elif attendu and attendu not in corps.decode(r.encoding or "utf-8", "replace"):
            detail = "la page s'ouvre, mais elle n'affiche pas le texte prévu"
    except (httpx.TimeoutException, TimeoutError):
        detail = "aucune réponse en 20 secondes"
    except httpx.HTTPError:
        detail = "connexion au site impossible"
    return {"ok": bloque or not detail, "code": code, "ms": round((time.perf_counter() - debut) * 1000), "detail": detail}


async def controler_avec_reprise(url, attendu=None):
    """Second essai avant de déclarer un échec : évite les alertes pour un simple hoquet réseau."""
    r = await controler(url, attendu)
    if not r["ok"]:
        await asyncio.sleep(5)
        r = await controler(url, attendu)
    return r


async def internet_ok():
    return any(r["ok"] for r in await asyncio.gather(*(controler(u) for u in TEMOINS)))


def _jours_certificat(hote):
    with connecter(hote) as s:
        with ssl.create_default_context().wrap_socket(s, server_hostname=hote) as t:
            fin = ssl.cert_time_to_seconds(t.getpeercert()["notAfter"])
    return int((fin - time.time()) // 86400)


async def jours_certificat(url):
    try:
        return await asyncio.to_thread(_jours_certificat, urlsplit(url).hostname)
    except OSError:
        return None  # injoignable ou invalide : la sonde principale signale déjà la panne


async def jours_domaine(hote):
    """Remonte de `site.com` vers `a.site.com` : le domaine enregistré n'a pas toujours deux parties (.co.ma, .com.bf)."""
    morceaux = hote.split(".")
    if hote.endswith(HEBERGEURS):
        return None
    for n in range(2, len(morceaux) + 1):
        jours = await _expiration(".".join(morceaux[-n:]))
        if jours is not None:
            return jours
    return None


async def _expiration(domaine):
    try:
        async with client(follow_redirects=True) as c:
            r = await c.get(f"https://rdap.org/domain/{domaine}")
            r.raise_for_status()
        for e in r.json().get("events", []):
            if e.get("eventAction") == "expiration":
                fin = datetime.fromisoformat(e["eventDate"].replace("Z", "+00:00"))
                return (fin - datetime.now(UTC)).days
    except (httpx.HTTPError, ValueError, KeyError):
        pass
    return None
