"""Sites surveillés, gérés depuis l'interface. Le jeton Railway est chiffré et ne ressort jamais de l'API."""
import asyncio
import base64
import hashlib
import ipaddress
import re
import socket
import unicodedata
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken

from .config import PLATEFORMES_INITIALES, env
from .railway import ErreurRailway
from .stats import ErreurStats

# Sel figé : le changer rendrait les jetons enregistrés illisibles.
_coffre = Fernet(base64.urlsafe_b64encode(
    hashlib.scrypt(env("MOT_DE_PASSE").encode(), salt=b"zsr-monitor-jetons", n=2**14, r=8, p=1, dklen=32)))


def chiffrer(texte):
    return _coffre.encrypt(texte.encode()).decode()


def cle_stats(base, pid):
    try:
        return _coffre.decrypt(base.un("SELECT cle_stats FROM plateformes WHERE id=?", pid).encode()).decode()
    except InvalidToken:
        raise ErreurStats("clé illisible depuis le changement de mot de passe : à ressaisir") from None


def jeton(base, pid):
    try:
        return _coffre.decrypt(base.un("SELECT jeton FROM plateformes WHERE id=?", pid).encode()).decode()
    except InvalidToken:
        raise ErreurRailway("jeton illisible depuis le changement de mot de passe : à ressaisir") from None


def _fiche(r):
    return {"id": r["id"], "nom": r["nom"], "jeton": bool(r["jeton"]), "stats": r["stats"],
            "site": {"url": r["site"], "attendu": r["attendu_site"]},
            "api": {"url": r["api"], "attendu": r["attendu_api"]} if r["api"] else None}


def lister(base):
    return [_fiche(r) for r in base.lire("SELECT * FROM plateformes ORDER BY rowid")]


def trouver(base, pid):
    return next((p for p in lister(base) if p["id"] == pid), None)


def cibles(base):
    """(identifiant, plateforme, type, réglages) de chaque adresse contrôlée."""
    for p in lister(base):
        for genre in ("site", "api"):
            if p[genre]:
                yield f"{p['id']}:{genre}", p, genre, p[genre]


def amorcer(base):
    """Sites de départ, une seule fois : un site supprimé ne doit pas revenir au redémarrage."""
    if base.etat("amorce"):
        return
    for p in PLATEFORMES_INITIALES:
        api = p.get("api") or {}
        base.ecrire("INSERT OR IGNORE INTO plateformes(id,nom,site,attendu_site,api,attendu_api) VALUES(?,?,?,?,?,?)",
                    p["id"], p["nom"], p["site"]["url"], p["site"].get("attendu", ""), api.get("url", ""), api.get("attendu", ""))
    base.poser("amorce", True)


async def normaliser(url):
    """Adresse publique en HTTPS uniquement : le moniteur ne doit pas servir à atteindre un réseau interne."""
    if "://" not in url:
        url = "https://" + url
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        raise ValueError("adresse invalide.") from None
    if u.scheme != "https":
        raise ValueError("l'adresse doit commencer par https://")
    if not u.hostname or "." not in u.hostname or u.username or port not in (None, 443):
        raise ValueError("adresse invalide.")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise ValueError(f"le domaine {u.hostname} n'existe pas ou n'est pas configuré.") from None
    if not all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos):
        raise ValueError("cette adresse n'est pas publique.")
    return url if u.path else url + "/"


def creer(base, f):
    texte = unicodedata.normalize("NFKD", f.nom).encode("ascii", "ignore").decode().lower()
    racine = re.sub(r"[^a-z0-9]+", "-", texte).strip("-") or "site"
    pid, n = racine, 2
    while trouver(base, pid):
        pid, n = f"{racine}-{n}", n + 1
    base.ecrire("INSERT INTO plateformes(id,nom,site,attendu_site,api,attendu_api,jeton,stats,cle_stats) VALUES(?,?,?,?,?,?,?,?,?)",
                pid, f.nom, f.site, f.attendu_site, f.api, f.attendu_api, chiffrer(f.jeton.strip()) if f.jeton.strip() else "",
                f.stats, chiffrer(f.cle_stats.strip()) if f.stats and f.cle_stats.strip() else "")
    return pid


def modifier(base, pid, f):
    ancien = trouver(base, pid)
    base.ecrire("UPDATE plateformes SET nom=?, site=?, attendu_site=?, api=?, attendu_api=? WHERE id=?",
                f.nom, f.site, f.attendu_site, f.api, f.attendu_api, pid)
    if f.jeton.strip() or f.retirer_jeton:
        base.ecrire("UPDATE plateformes SET jeton=? WHERE id=?", chiffrer(f.jeton.strip()) if f.jeton.strip() else "", pid)
        for cle in ("railway", "source"):
            base.ecrire("DELETE FROM etats WHERE cle=?", f"{cle}:{pid}")
    if f.stats != ancien["stats"] or f.cle_stats.strip():
        base.ecrire("UPDATE plateformes SET stats=? WHERE id=?", f.stats, pid)
        if f.cle_stats.strip() or not f.stats:
            base.ecrire("UPDATE plateformes SET cle_stats=? WHERE id=?", chiffrer(f.cle_stats.strip()) if f.stats else "", pid)
        for cle in ("stats", "source_stats", "admins"):
            base.ecrire("DELETE FROM etats WHERE cle=?", f"{cle}:{pid}")
    for genre, nouvelle in (("site", f.site), ("api", f.api)):
        if (ancien[genre] or {}).get("url", "") != nouvelle:  # les anciens relevés décrivent une autre adresse
            base.ecrire("DELETE FROM etats WHERE cle IN (?,?,?,?)", f"certificat:{pid}:{genre}", f"reference:{pid}:{genre}",
                        f"controles:{pid}", f"domaine:{pid}")
            base.ecrire("DELETE FROM mesures WHERE cible=?", f"{pid}:{genre}")
            base.ecrire("DELETE FROM alertes WHERE plateforme=? AND fin IS NULL", pid)


def supprimer(base, pid):
    base.ecrire("DELETE FROM plateformes WHERE id=?", pid)
    for genre in ("site", "api"):
        base.ecrire("DELETE FROM mesures WHERE cible=?", f"{pid}:{genre}")
        base.ecrire("DELETE FROM etats WHERE cle IN (?,?)", f"certificat:{pid}:{genre}", f"reference:{pid}:{genre}")
    for cle in ("domaine", "controles", "railway", "source", "journaux", "stats", "source_stats", "admins"):
        base.ecrire("DELETE FROM etats WHERE cle=?", f"{cle}:{pid}")
    for table in ("series", "alertes", "visites", "pages"):
        base.ecrire(f"DELETE FROM {table} WHERE plateforme=?", pid)
