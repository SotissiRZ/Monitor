"""Visiteurs lus chez Cloudflare avec une clé en lecture seule : aucun code à poser sur le site, quel que soit son hébergeur."""
import time
from datetime import UTC, datetime, timedelta

import httpx

from .config import AGENT
from .reseau import client
from .sondes import HEBERGEURS
from .visites import hote

# Adresses prêtées : leur propriétaire est l'hébergeur, pas le client.
PRETEES = (*HEBERGEURS, ".myshopify.com", ".wixsite.com", ".wordpress.com", ".blogspot.com", ".webflow.io", ".lovable.app")
API = "https://api.cloudflare.com/client/v4"
JOURS = 30
Q_JOURS = """query($z:string!,$d:Date!){ viewer{ zones(filter:{zoneTag:$z}){
  httpRequests1dGroups(limit:40,orderBy:[date_ASC],filter:{date_geq:$d}){
    dimensions{date} uniq{uniques} sum{pageViews threats countryMap{clientCountryName requests}} } } } }"""
VENDEURS = {"ovh": "OVH", "anycast.me": "OVH", "domaincontrol": "GoDaddy", "gandi": "Gandi", "lws": "LWS", "hostinger": "Hostinger", "dns-parking": "Hostinger",
            "registrar-servers": "Namecheap", "ionos": "IONOS", "ui-dns": "IONOS", "awsdns": "Amazon", "googledomains": "Google", "vercel-dns": "Vercel",
            "wixdns": "Wix", "wordpress": "WordPress.com", "infomaniak": "Infomaniak", "o2switch": "o2switch"}


class ErreurCloudflare(Exception):
    pass


def _parents(h):
    m = h.split(".")
    return [".".join(m[i:]) for i in range(len(m) - 1)]


async def _appel(c, cle, methode, chemin, **kw):
    try:
        r = await c.request(methode, API + chemin, headers={"Authorization": f"Bearer {cle}"}, **kw)
        d = r.json()
    except (httpx.HTTPError, ValueError, UnicodeError):  # UnicodeError : caractères impossibles dans une clé
        raise ErreurCloudflare("Cloudflare ne répond pas. Réessayez dans quelques minutes.") from None
    if not isinstance(d, dict):
        raise ErreurCloudflare("Cloudflare a donné une réponse inattendue.")
    if r.status_code in (400, 401, 403) and chemin.startswith("/zones"):
        raise ErreurCloudflare("Cloudflare refuse cette clé. Vérifiez qu'elle est copiée en entier et toujours active.")
    if d.get("errors") or r.status_code >= 400:
        raise ErreurCloudflare("Cette clé ne permet pas de lire les statistiques. Recréez-la avec le lien proposé.")
    return d


async def trouver_zone(c, cle, url):
    """Identifiant du domaine chez Cloudflare, ou None si la clé ne le couvre pas."""
    for nom in _parents(hote(url)):
        zones = (await _appel(c, cle, "GET", "/zones", params={"name": nom})).get("result") or []
        if zones:
            return zones[0]["id"]
    return None


async def relever(c, cle, zone, depuis=""):
    debut = max(depuis, (datetime.now(UTC) - timedelta(days=JOURS - 1)).strftime("%Y-%m-%d"))
    d = await _appel(c, cle, "POST", "/graphql", json={"query": Q_JOURS, "variables": {"z": zone, "d": debut}})
    try:
        groupes = d["data"]["viewer"]["zones"][0]["httpRequests1dGroups"]
        pays = {}
        for g in groupes:
            for x in g["sum"]["countryMap"]:
                pays[x["clientCountryName"]] = pays.get(x["clientCountryName"], 0) + x["requests"]
        return {"zone": zone, "pays": dict(sorted(pays.items(), key=lambda x: -x[1])[:8]),
                "jours": [{"jour": g["dimensions"]["date"], "visiteurs": g["uniq"]["uniques"], "vues": g["sum"]["pageViews"], "menaces": g["sum"]["threats"]}
                          for g in groupes]}
    except (KeyError, IndexError, TypeError):
        raise ErreurCloudflare("Cloudflare a donné une réponse inattendue.") from None


async def passage(url, avant):
    """Les visites du site passent-elles par Cloudflare, et depuis quel jour si Monitor a vu le changement ?

    Cloudflare compte tout le domaine : avant ce jour, ses chiffres viennent d'autres adresses que celle du site.
    """
    try:
        async with client() as c, c.stream("GET", url) as rep:
            proxy = "cf-ray" in rep.headers
    except httpx.HTTPError:  # site injoignable : on garde ce qu'on savait
        return {"proxy": avant.get("proxy", False), "depuis": avant.get("depuis", "")}
    change = proxy and avant.get("proxy") is False
    return {"proxy": proxy, "depuis": datetime.now(UTC).strftime("%Y-%m-%d") if change else avant.get("depuis", "") if proxy else ""}


def client_api():
    return httpx.AsyncClient(headers={"User-Agent": AGENT}, timeout=20)


def sans_nos_controles(base, pid, jours):
    """Monitor ouvre la page chaque minute : ces pages vues ne sont pas des visiteurs."""
    depuis = int(time.time()) - (JOURS + 1) * 86400
    nous = {r["jour"]: r["n"] for r in base.lire(
        "SELECT date(ts,'unixepoch') jour, COUNT(*) n FROM mesures WHERE cible=? AND ts>? AND ok GROUP BY jour", f"{pid}:site", depuis)}
    return [{**j, "vues": max(0, j["vues"] - nous.get(j["jour"], 0))} for j in jours]


async def domaine(url):
    """Où le nom de domaine est géré, et si les visites passent déjà par Cloudflare. Sert à montrer les bonnes étapes."""
    h = hote(url)
    r = {"gere": "inconnu", "nom": "", "serveurs": [], "proxy": False, "vercel": False, "domaine": h}
    async with client() as c:
        try:
            async with c.stream("GET", url) as rep:
                r["proxy"], r["vercel"] = "cf-ray" in rep.headers, "x-vercel-id" in rep.headers
        except httpx.HTTPError:
            pass
        if ("." + h).endswith(PRETEES):
            return {**r, "gere": "hebergeur"}
        try:
            for nom in _parents(h):
                rep = (await c.get("https://dns.google/resolve", params={"name": nom, "type": "NS"})).json()
                ns = sorted(x["data"].rstrip(".").lower() for x in rep.get("Answer", []) if x["type"] == 2 and x["name"].rstrip(".").lower() == nom)
                if ns:
                    vendeur = next((v for m, v in VENDEURS.items() if m in ns[0]), "")
                    chez = ns[0].endswith(".ns.cloudflare.com")
                    return {**r, "gere": "cloudflare" if chez else "ailleurs", "nom": vendeur, "serveurs": ns, "domaine": nom}
        except (httpx.HTTPError, ValueError, KeyError):
            pass
    return r
