"""Sites surveillés, gérés depuis l'interface. Le jeton Railway est chiffré et ne ressort jamais de l'API."""
import asyncio
import base64
import hashlib
import hmac
import re
import secrets
import unicodedata
from datetime import date
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken

from .cloudflare import ErreurCloudflare
from .config import PLATEFORMES_INITIALES, env
from .railway import ErreurRailway
from .reseau import adresses_publiques
from .stats import ErreurStats
from .visites import hote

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


def cle_cf(base, pid):
    try:
        return _coffre.decrypt(base.un("SELECT cle_cf FROM plateformes WHERE id=?", pid).encode()).decode()
    except InvalidToken:
        raise ErreurCloudflare("Clé illisible depuis le changement de mot de passe : à ressaisir.") from None


def poser_cf(base, pid, cle):
    base.ecrire("UPDATE plateformes SET cle_cf=? WHERE id=?", chiffrer(cle) if cle else "", pid)
    base.ecrire("DELETE FROM etats WHERE cle IN (?,?)", f"cloudflare:{pid}", f"source_cf:{pid}")


def jeton(base, pid):
    try:
        return _coffre.decrypt(base.un("SELECT jeton FROM plateformes WHERE id=?", pid).encode()).decode()
    except InvalidToken:
        raise ErreurRailway("jeton illisible depuis le changement de mot de passe : à ressaisir") from None


def _fiche(r):
    return {"id": r["id"], "nom": r["nom"], "proprietaire": r["proprietaire"], "preuve": bool(r["preuve"]),
            "jeton": bool(r["jeton"]), "stats": r["stats"],
            "cf": bool(r["cle_cf"]), "echeance": r["echeance"],
            "site": {"url": r["site"], "attendu": r["attendu_site"]},
            "api": {"url": r["api"], "attendu": r["attendu_api"]} if r["api"] else None}


def lister(base, compte=None):
    """Tous les sites pour la surveillance ; ceux d'un seul compte pour l'interface."""
    if compte is None:
        return [_fiche(r) for r in base.lire("SELECT * FROM plateformes ORDER BY rowid")]
    return [_fiche(r) for r in base.lire("SELECT * FROM plateformes WHERE proprietaire=? ORDER BY rowid", compte)]


def trouver(base, pid):
    r = base.lire("SELECT * FROM plateformes WHERE id=?", pid)
    return _fiche(r[0]) if r else None


def jours_domaine(base, p):
    """Jours avant l'expiration du domaine : date trouvée automatiquement, sinon celle saisie à la main."""
    jours = base.etat(f"domaine:{p['id']}")
    if jours is None and p.get("echeance"):
        return (date.fromisoformat(p["echeance"]) - date.today()).days
    return jours


def adresses(p):
    """(identifiant, plateforme, type, réglages) de chaque adresse contrôlée d'un site."""
    for genre in ("site", "api"):
        if p[genre]:
            yield f"{p['id']}:{genre}", p, genre, p[genre]


def cibles(base):
    for p in lister(base):
        yield from adresses(p)


def code_preuve(p):
    """Code que seul le responsable du site peut publier. Propre à un compte et à un domaine : rien à enregistrer."""
    cle = hashlib.sha256(b"preuve:" + env("MOT_DE_PASSE").encode()).digest()
    return "monitor-" + hmac.new(cle, f"{p['proprietaire']}:{hote(p['site']['url'])}".encode(), hashlib.sha256).hexdigest()[:32]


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
        raise ValueError("cette adresse ne semble pas correcte.") from None
    if u.scheme != "https":
        raise ValueError("l'adresse doit commencer par https://")
    if not u.hostname or "." not in u.hostname or u.username or port not in (None, 443):
        raise ValueError("cette adresse ne semble pas correcte.")
    try:
        await asyncio.to_thread(adresses_publiques, u.hostname)
    except PermissionError:
        raise ValueError("cette adresse n'est pas accessible depuis Internet.") from None
    except OSError:
        raise ValueError(f"{u.hostname} est introuvable. Vérifiez l'orthographe.") from None
    return url if u.path else url + "/"


def creer(base, f, compte):
    texte = unicodedata.normalize("NFKD", f.nom).encode("ascii", "ignore").decode().lower()
    racine = re.sub(r"[^a-z0-9]+", "-", texte).strip("-") or "site"
    pid = f"{racine}-{secrets.token_hex(4)}"  # au hasard : ne dit rien des sites des autres
    base.ecrire("INSERT INTO plateformes(id,nom,site,attendu_site,api,attendu_api,jeton,stats,cle_stats,proprietaire,preuve) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                pid, f.nom, f.site, f.attendu_site, f.api, f.attendu_api, chiffrer(f.jeton.strip()) if f.jeton.strip() else "",
                f.stats, chiffrer(f.cle_stats.strip()) if f.stats and f.cle_stats.strip() else "",
                compte["id"], bool(compte["admin"] and f.autorise))
    return pid


def modifier(base, pid, f):
    ancien = trouver(base, pid)
    if base.un("SELECT admin FROM comptes WHERE id=?", ancien["proprietaire"]):
        base.ecrire("UPDATE plateformes SET preuve=? WHERE id=?", f.autorise, pid)
    elif hote(f.site) != hote(ancien["site"]["url"]):
        base.ecrire("UPDATE plateformes SET preuve=0 WHERE id=?", pid)  # un autre domaine : à prouver de nouveau
    if hote(f.site) != hote(ancien["site"]["url"]):
        base.ecrire("UPDATE plateformes SET echeance='' WHERE id=?", pid)
        poser_cf(base, pid, "")  # la clé lisait les visites de l'ancien domaine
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
    for cle in ("evites", "domaine", "controles", "railway", "source", "journaux", "stats", "source_stats", "admins", "mesure", "cloudflare", "source_cf"):
        base.ecrire("DELETE FROM etats WHERE cle=?", f"{cle}:{pid}")
    for table in ("series", "alertes", "visites", "pages", "provenances"):
        base.ecrire(f"DELETE FROM {table} WHERE plateforme=?", pid)
