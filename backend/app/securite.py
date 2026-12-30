"""Audit de sécurité fait de l'extérieur, sans rien forcer : lecture de pages publiques et de réglages visibles.

Chaque contrôle est indépendant et rend {id, nom, ton, court, texte, corriger}. Un contrôle impossible reste
« inconnu », jamais « ok ». Une valeur secrète trouvée n'est ni enregistrée ni affichée.
"""
import asyncio
import re
import socket
import ssl
import time
import warnings
from urllib.parse import urljoin, urlsplit

import httpx

from .config import SEUILS
from .sondes import client, filtre

FICHIERS = {
    **dict.fromkeys(("/.env", "/.env.local", "/.env.production", "/backend/.env"), re.compile(rb"(?m)^\s*(export\s+)?[A-Z][A-Z0-9_]{2,}\s*=")),
    "/.git/config": re.compile(rb"\[core\]"),
    "/db.sqlite3": re.compile(rb"^SQLite format 3"),
    **dict.fromkeys(("/backup.sql", "/dump.sql"), re.compile(rb"(?i)(CREATE TABLE|INSERT INTO|PostgreSQL database dump)")),
    "/docker-compose.yml": re.compile(rb"(?m)^services:"),
}
DOCS = {
    **dict.fromkeys(("/swagger/", "/api/docs/", "/api/docs", "/docs", "/redoc/"), re.compile(rb"(?i)swagger-ui|redoc")),
    **dict.fromkeys(("/openapi.json", "/api/schema/", "/api/schema"), re.compile(rb"(?i)\"?openapi\"?\s*:")),
}
DIAGNOSTIC = {
    **dict.fromkeys(("/api/version/", "/version", "/debug", "/info"), re.compile(rb"(?i)keys_detected|api_key|secret_key|database_url|password")),
    "/metrics": re.compile(rb"(?m)^# (HELP|TYPE) "),
}
SECRETS = {
    "clé Stripe": rb"\b[sr]k_live_[0-9a-zA-Z]{20,}", "clé AWS": rb"\bAKIA[0-9A-Z]{16}\b", "clé Brevo": rb"\bx(?:keysib|smtpsib)-[0-9a-f]{40,}",
    "clé SendGrid": rb"\bSG\.[\w-]{22}\.[\w-]{43}", "jeton GitHub": rb"\bgh[pousr]_[A-Za-z0-9]{36}", "clé Anthropic": rb"\bsk-ant-[\w-]{30,}",
    "clé OpenAI": rb"\bsk-proj-[\w-]{40,}", "clé privée": rb"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----(?:\\n|\s)+[A-Za-z0-9+/]{40}",
}
SECRETS = {nom: re.compile(m) for nom, m in SECRETS.items()}
ORIGINE = "https://controle-monitor.example"
POIDS = {"critique": 40, "haute": 15, "moyenne": 5}


def resultat(ton, court, texte, corriger=""):
    return {"ton": ton, "court": court, "texte": texte, "corriger": corriger}


async def _lire(c, url, taille=65536, **kw):
    corps = b""
    async with c.stream("GET", url, **kw) as r:
        async for bloc in r.aiter_bytes():
            corps += bloc
            if len(corps) >= taille:
                break
    return r, corps


def racines(p):
    """Adresse de base du site, puis de l'API si elle est différente."""
    return list(dict.fromkeys(f"https://{urlsplit(p[g]['url']).netloc}" for g in ("site", "api") if p.get(g)))


async def _trouver(c, p, motifs):
    async def un(url, motif):
        r, corps = await _lire(c, url)
        return url if r.status_code == 200 and motif.search(corps) else None
    trouves = await asyncio.gather(*(un(racine + chemin, m) for racine in racines(p) for chemin, m in motifs.items()))
    return [u for u in trouves if u]


# ---------- Fuites ----------

async def fichiers(c, p):
    t = await _trouver(c, p, FICHIERS)
    return resultat("critique", "Exposés", ", ".join(t), "Bloquer l'accès immédiatement, puis changer TOUS les secrets que contient ce fichier.") if t \
        else resultat("ok", "Protégés", "Aucun fichier de configuration, dépôt ou sauvegarde accessible.")


async def _scripts(c, p):
    url = p["site"]["url"]
    r, page = await _lire(c, url, 2_000_000, follow_redirects=True)
    hote = r.url.host
    adresses = [urljoin(str(r.url), a) for a in re.findall(r"""<script[^>]+src=["']([^"']+)""", page.decode("utf-8", "replace"))]
    adresses = [a for a in dict.fromkeys(adresses) if urlsplit(a).hostname == hote and urlsplit(a).scheme == "https"][:20]
    return page, adresses


async def cles_publiees(c, p):
    page, adresses = await _scripts(c, p)
    textes = [("la page", page)] + [(urlsplit(a).path, corps) for a, (_, corps) in zip(
        adresses, await asyncio.gather(*(_lire(c, a, 3_000_000) for a in adresses)), strict=True)]
    t = [f"{nom} dans {ou}" for ou, corps in textes for nom, motif in SECRETS.items() if motif.search(corps)]
    return resultat("critique", "Clé visible", "; ".join(t), "Révoquer cette clé tout de suite chez le fournisseur, puis la déplacer côté serveur.") if t \
        else resultat("ok", "Aucune", f"Aucune clé secrète connue dans la page et ses {len(adresses)} scripts.")


async def code_source(c, p):
    _, adresses = await _scripts(c, p)
    if not adresses:
        return resultat("ok", "Protégé", "Aucun script à contrôler.")
    r = await asyncio.gather(*(_lire(c, a.split("?")[0] + ".map", 4096) for a in adresses[:6]))
    t = [a for a, (rep, corps) in zip(adresses, r, strict=False) if rep.status_code == 200 and b'"version"' in corps]
    return resultat("moyenne", "Lisible", f"Le code d'origine se télécharge : {urlsplit(t[0]).path}.map", "Désactiver productionBrowserSourceMaps dans next.config.") if t \
        else resultat("ok", "Protégé", "Le code d'origine du site n'est pas téléchargeable.")


async def debug(c, p):
    pages = await asyncio.gather(*(_lire(c, r + "/monitor-page-inexistante") for r in racines(p)))
    return resultat("critique", "Actif", "Les pages d'erreur Django révèlent la configuration.",
                    "Mettre DEBUG=False dans les variables du serveur et redéployer.") \
        if any(b"DEBUG = True" in corps for _, corps in pages) else resultat("ok", "Désactivé", "Les pages d'erreur ne révèlent rien.")


async def diagnostic(c, p):
    t = await _trouver(c, p, DIAGNOSTIC)
    return resultat("moyenne", "Visibles", f"Page technique ouverte à tous : {', '.join(t)}", "Supprimer cette page ou la réserver aux administrateurs.") if t \
        else resultat("ok", "Protégées", "Aucune page de diagnostic publique trouvée.")


async def versions(c, p):
    t = []
    for racine in racines(p):
        r, _ = await _lire(c, racine + "/")
        t += [f"{k} : {v}" for k in ("server", "x-powered-by") if (v := r.headers.get(k, "")) and (re.search(r"\d", v) or k == "x-powered-by")]
    return resultat("moyenne", "Annoncées", "; ".join(dict.fromkeys(t)), "Masquer ces en-têtes (poweredByHeader: false dans next.config).") if t \
        else resultat("ok", "Masquées", "Les logiciels et leurs versions ne sont pas annoncés.")


# ---------- Portes d'entrée ----------

async def administration(c, p):
    async def un(racine):
        r, corps = await _lire(c, racine + "/admin/login/")
        return racine + "/admin/" if r.status_code == 200 and b"csrfmiddlewaretoken" in corps else None
    t = [u for u in await asyncio.gather(*map(un, racines(p))) if u]
    return resultat("moyenne", "Ouverte à tous", f"Page de connexion à l'adresse habituelle, première visée par les robots : {', '.join(t)}",
                    "Changer l'adresse de l'admin Django, limiter les essais et activer la double authentification.") if t \
        else resultat("ok", "Non trouvée", "Pas d'administration Django à l'adresse habituelle.")


async def documentation(c, p):
    t = await _trouver(c, p, DOCS)
    return resultat("moyenne", "Publique", f"Le plan complet de l'API est lisible : {', '.join(t)}", "La réserver aux administrateurs ou la désactiver en production.") if t \
        else resultat("ok", "Privée", "Aucune documentation d'API publique trouvée.")


async def cors(c, p):
    ouvert = []
    for g in ("site", "api"):
        if p.get(g):
            r, _ = await _lire(c, p[g]["url"], headers={"Origin": ORIGINE})
            if r.headers.get("access-control-allow-origin") == ORIGINE:
                ouvert.append((p[g]["url"], r.headers.get("access-control-allow-credentials") == "true"))
    if not ouvert:
        return resultat("ok", "Limité", "Un site inconnu ne peut pas utiliser la session de vos visiteurs.")
    return resultat("haute" if any(x for _, x in ouvert) else "moyenne", "Ouvert", f"N'importe quel site est accepté par {ouvert[0][0]}",
                    "Dans django-cors-headers, lister vos domaines dans CORS_ALLOWED_ORIGINS et retirer CORS_ALLOW_ALL_ORIGINS.")


# ---------- Échanges ----------

async def https(c, p):
    clairs = []
    for racine in racines(p):
        try:
            r, _ = await _lire(c, racine.replace("https://", "http://") + "/")
        except httpx.ConnectError:
            continue  # port 80 fermé : rien ne circule en clair
        if not (r.is_redirect and r.headers.get("location", "").startswith("https://")):
            clairs.append(racine.replace("https://", "http://"))
    return resultat("haute", "Non forcé", f"Pas de renvoi vers la version chiffrée : {', '.join(clairs)}", "Rediriger tout le trafic HTTP vers HTTPS.") if clairs \
        else resultat("ok", "Forcé", "Les visites non chiffrées sont renvoyées vers HTTPS.")


def _accepte_ancien_tls(hote):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        x = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        x.check_hostname, x.verify_mode = False, ssl.CERT_NONE  # seul le protocole nous intéresse ici
        x.minimum_version, x.maximum_version = ssl.TLSVersion.TLSv1, ssl.TLSVersion.TLSv1_1
        x.set_ciphers("ALL:@SECLEVEL=0")
    with socket.create_connection((hote, 443), timeout=10) as s:
        try:
            with x.wrap_socket(s, server_hostname=hote):
                return True
        except (ssl.SSLError, ConnectionResetError):
            return False


async def chiffrement(c, p):
    hotes = [urlsplit(r).hostname for r in racines(p)]
    vieux = [h for h, v in zip(hotes, await asyncio.gather(*(asyncio.to_thread(_accepte_ancien_tls, h) for h in hotes)), strict=True) if v]
    return resultat("moyenne", "Ancien accepté", f"TLS 1.0 ou 1.1, abandonnés depuis 2021, sont acceptés par {', '.join(vieux)}",
                    "Exiger TLS 1.2 au minimum chez l'hébergeur, ou passer par Cloudflare avec ce réglage.") if vieux \
        else resultat("ok", "Moderne", "Seuls TLS 1.2 et 1.3 sont acceptés.")


async def entetes(c, p):
    r, _ = await _lire(c, p["site"]["url"], follow_redirects=True)
    h, csp = r.headers, r.headers.get("content-security-policy", "")
    tous = {
        "Strict-Transport-Security": "strict-transport-security" in h, "Content-Security-Policy": bool(csp),
        "X-Content-Type-Options": "x-content-type-options" in h, "X-Frame-Options": "x-frame-options" in h or "frame-ancestors" in csp,
        "Referrer-Policy": "referrer-policy" in h, "Permissions-Policy": "permissions-policy" in h,
    }
    m = [nom for nom, present in tous.items() if not present]
    return resultat("moyenne", f"{len(tous) - len(m)} sur {len(tous)}", f"Manquants : {', '.join(m)}.", "Les ajouter dans headers() de next.config.") if m \
        else resultat("ok", "Complets", f"Les {len(tous)} en-têtes contrôlés sont présents.")


async def cookies(c, p):
    adresses = [p[g]["url"] for g in ("site", "api") if p.get(g)] + [r + "/admin/login/" for r in racines(p)]
    pb, n = [], 0
    for r, _ in await asyncio.gather(*(_lire(c, a) for a in adresses)):
        for brut in r.headers.get_list("set-cookie"):
            nom, attributs = brut.split("=", 1)[0].strip(), {a.split("=")[0].strip().lower() for a in brut.split(";")[1:]}
            if not re.search(r"(?i)sess|token|jwt|auth|csrf|xsrf", nom):
                continue  # préférence d'affichage : rien à protéger
            n += 1
            manque = [a for a in ("Secure", "SameSite") if a.lower() not in attributs]
            if not re.search(r"(?i)csrf|xsrf", nom) and "httponly" not in attributs:
                manque.append("HttpOnly")
            if manque:
                pb.append(f"{nom} sans {' ni '.join(manque)}")
    return resultat("moyenne", "À durcir", "; ".join(dict.fromkeys(pb)), "Dans Django : SESSION_COOKIE_SECURE et CSRF_COOKIE_SECURE à True.") if pb \
        else resultat("ok", "Protégés", f"{n} cookie{'s' if n > 1 else ''} de connexion contrôlé{'s' if n > 1 else ''}, bien configuré{'s' if n > 1 else ''}." if n
                      else "Aucun cookie de connexion déposé par les pages contrôlées.")


# ---------- Domaine ----------

async def _txt(c, nom):
    r = await c.get("https://dns.google/resolve", params={"name": nom, "type": "TXT"})
    r.raise_for_status()
    d = r.json()
    if d["Status"] not in (0, 3):  # 3 : le nom n'existe pas, donc pas d'enregistrement
        raise ValueError("réponse DNS inexploitable")
    return ["".join(re.findall(r'"([^"]*)"', x["data"])) or x["data"] for x in d.get("Answer", []) if x["type"] == 16]


async def courriel(c, p):
    morceaux = urlsplit(p["site"]["url"]).hostname.split(".")
    noms = [".".join(morceaux[i:]) for i in range(len(morceaux) - 1)]
    spf = [t for n in noms for t in await _txt(c, n) if t.lower().startswith("v=spf1")]
    dmarc = [t for n in noms for t in await _txt(c, "_dmarc." + n) if t.lower().startswith("v=dmarc1")]
    m = ([] if spf else ["SPF absent"]) + ([] if dmarc else ["DMARC absent"])
    if dmarc and re.search(r"(?i)\bp\s*=\s*none", dmarc[0]):
        m.append("DMARC en simple observation")
    return resultat("moyenne", "Usurpable", f"Un escroc peut envoyer des e-mails à votre nom : {', '.join(m)}.",
                    "Ajouter les enregistrements DNS SPF et DMARC, puis passer DMARC à p=quarantine. Brevo fournit les valeurs.") if m \
        else resultat("ok", "Protégés", "SPF et DMARC empêchent d'envoyer des e-mails à votre nom.")


async def parefeu(c, p):
    r, _ = await _lire(c, p["site"]["url"])
    return resultat("ok", "Actif", "Le trafic passe par Cloudflare.") if "cf-ray" in r.headers \
        else resultat("moyenne", "Inactif", "Le trafic ne passe pas par Cloudflare : aucune attaque n'est filtrée en amont.",
                      "Dans Cloudflare > DNS, activer le nuage orange, après avoir réglé SSL/TLS sur « Full (strict) ».")


CONTROLES = (
    ("fichiers", "Fichiers sensibles", fichiers), ("cles", "Clés secrètes dans le code", cles_publiees), ("debug", "Mode DEBUG", debug),
    ("https", "HTTPS obligatoire", https), ("cors", "Accès depuis d'autres sites", cors), ("admin", "Page d'administration", administration),
    ("chiffrement", "Chiffrement", chiffrement), ("entetes", "En-têtes de protection", entetes), ("cookies", "Cookies", cookies),
    ("courriel", "E-mails à votre nom", courriel), ("parefeu", "Pare-feu Cloudflare", parefeu), ("docs", "Documentation de l'API", documentation),
    ("diagnostic", "Pages techniques", diagnostic), ("sources", "Code source", code_source), ("versions", "Versions des logiciels", versions),
)


async def _refuser_filtre(r):
    if filtre(r):  # sinon on noterait la page anti-robots à la place du site
        raise ValueError("page anti-robots")


async def auditer(p):
    limite = httpx.Limits(max_connections=6)  # rester discret : un audit ne doit pas ressembler à une attaque
    async with client(follow_redirects=False, limits=limite) as c:
        c.event_hooks = {"response": [_refuser_filtre]}
        async def un(cle, nom, f):
            try:
                async with asyncio.timeout(60):
                    r = await f(c, p)
            except (httpx.HTTPError, OSError, ValueError, KeyError):  # TimeoutError est une OSError
                r = resultat("inconnu", "Inconnu", "Contrôle impossible pour le moment, nouvel essai dans une heure.")
            return {"id": cle, "nom": nom, **r}
        return await asyncio.gather(*(un(*x) for x in CONTROLES))


def completer(nouveaux, anciens):
    """Contrôle impossible cette fois : garder le dernier résultat connu, pour ne pas gonfler la note."""
    connus = {c["id"]: c for c in anciens or [] if c["ton"] != "inconnu"}
    suffixe = " (dernier résultat connu)"
    return [{**connus[c["id"]], "texte": connus[c["id"]]["texte"].removesuffix(suffixe) + suffixe}
            if c["ton"] == "inconnu" and c["id"] in connus else c for c in nouveaux]


def _echeance(cle, nom, jours, seuil, ton_seuil, grave, corriger):
    if jours is None:
        return {"id": cle, "nom": nom, **resultat("inconnu", "Inconnu", "Échéance non trouvée.")}
    ton = "critique" if jours <= grave else ton_seuil if jours <= seuil else "ok"
    return {"id": cle, "nom": nom, **resultat(ton, f"{jours} j", f"Expire dans {jours} jours.", "" if ton == "ok" else corriger)}


def bilan(base, p):
    """Tous les contrôles d'un site et sa note sur 100. Les contrôles inconnus ne comptent pas."""
    pid = p["id"]
    controles = base.etat(f"controles:{pid}", [])
    certificats = [j for g in ("site", "api") if (j := base.etat(f"certificat:{pid}:{g}")) is not None]
    logiciel = base.etat(f"stats:{pid}") or {}
    if controles:
        controles = controles + [
            _echeance("certificat", "Certificat HTTPS", min(certificats, default=None), SEUILS["certificat_jours"], "haute", 3, "Vérifier le domaine chez l'hébergeur."),
            _echeance("domaine", "Nom de domaine", base.etat(f"domaine:{pid}"), SEUILS["domaine_jours"], "moyenne", 7,
                      "Renouveler le domaine et activer le renouvellement automatique."),
            *([{"id": "django", "nom": "Version de Django", **version_django(logiciel["django"])}] if logiciel.get("django") else [])]
    note = max(0, 100 - sum(POIDS.get(c["ton"], 0) for c in controles)) if any(c["ton"] != "inconnu" for c in controles) else None
    return {"note": note, "controles": controles}


# Fin du support de sécurité, d'après djangoproject.com/download. À compléter à chaque nouvelle version.
DJANGO_FIN = {"4.2": "2026-04", "5.0": "2025-04", "5.1": "2025-12", "5.2": "2028-04", "6.0": "2027-04"}


def version_django(v, mois=None):
    serie = ".".join(v.split(".")[:2])
    fin = DJANGO_FIN.get(serie)
    if fin is None and serie.split(".")[0].isdigit() and int(serie.split(".")[0]) >= 5:
        return resultat("inconnu", v, "Version inconnue du moniteur.")
    if fin is None or fin < (mois or time.strftime("%Y-%m")):
        return resultat("haute", v, f"Django {v} ne reçoit plus de correctifs de sécurité.", "Passer à Django 5.2, maintenu jusqu'en avril 2028.")
    return resultat("ok", v, f"Django {serie} reçoit des correctifs jusqu'en {fin[5:]}/{fin[:4]}.")
