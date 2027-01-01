"""Audit de sécurité fait de l'extérieur, sans rien forcer : lecture de pages publiques et de réglages visibles.

Chaque contrôle est indépendant et rend {id, nom, ton, court, texte, corriger, technique}. Les textes s'adressent à
tout le monde ; `technique` donne à un développeur l'adresse ou le réglage exact. Un contrôle impossible reste
« inconnu », jamais « ok ». Une valeur secrète trouvée n'est ni enregistrée ni affichée.
"""
import asyncio
import re
import ssl
import time
import warnings
from urllib.parse import urljoin, urlsplit

import httpx

from .config import SEUILS
from .plateformes import code_preuve, hote, jours_domaine
from .reseau import client, connecter, lire
from .sondes import filtre

FICHIERS = {
    **dict.fromkeys(("/.env", "/.env.local", "/.env.production", "/backend/.env"), re.compile(rb"(?m)^\s*(export\s+)?[A-Z][A-Z0-9_]{2,}\s*=")),
    "/.git/config": re.compile(rb"\[core\]"),
    "/db.sqlite3": re.compile(rb"^SQLite format 3"),
    **dict.fromkeys(("/backup.sql", "/dump.sql"), re.compile(rb"(?i)(CREATE TABLE|INSERT INTO|PostgreSQL database dump)")),
    "/docker-compose.yml": re.compile(rb"(?m)^services:"),
    **dict.fromkeys(("/config.json", "/appsettings.json"), re.compile(rb"(?i)\"?(password|secret|api_?key|database_?url|connection_?string)\"?\s*[:=]")),
    "/wp-config.php.bak": re.compile(rb"(?i)DB_PASSWORD|DB_NAME"),
    "/.DS_Store": re.compile(rb"Bud1"),
}
DOCS = {
    **dict.fromkeys(("/swagger/", "/api/docs/", "/api/docs", "/docs", "/redoc/"), re.compile(rb"(?i)swagger-ui|redoc")),
    **dict.fromkeys(("/openapi.json", "/api/schema/", "/api/schema"), re.compile(rb"(?i)\"?openapi\"?\s*:")),
}
DIAGNOSTIC = {
    **dict.fromkeys(("/api/version/", "/version", "/debug", "/info"), re.compile(rb"(?i)keys_detected|api_key|secret_key|database_url|password")),
    "/metrics": re.compile(rb"(?m)^# (HELP|TYPE) "),
    **dict.fromkeys(("/phpinfo.php", "/info.php"), re.compile(rb"(?i)<title>phpinfo\(\)|PHP Version\s*<")),
    **dict.fromkeys(("/server-status", "/server-info"), re.compile(rb"(?i)Apache Server (Status|Information)")),
}
# Dossiers qui, mal réglés, affichent la liste de leur contenu à tout visiteur.
REPERTOIRES = ("/uploads/", "/backup/", "/files/", "/media/")
LISTING = re.compile(rb"(?i)<title>\s*Index of /|Directory listing for|<h1>\s*Index of /")
SECRETS = {
    "clé Stripe": rb"\b[sr]k_live_[0-9a-zA-Z]{20,}", "clé AWS": rb"\bAKIA[0-9A-Z]{16}\b", "clé Brevo": rb"\bx(?:keysib|smtpsib)-[0-9a-f]{40,}",
    "clé SendGrid": rb"\bSG\.[\w-]{22}\.[\w-]{43}", "jeton GitHub": rb"\bgh[pousr]_[A-Za-z0-9]{36}", "clé Anthropic": rb"\bsk-ant-[\w-]{30,}",
    "clé OpenAI": rb"\bsk-proj-[\w-]{40,}", "clé privée": rb"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----(?:\\n|\s)+[A-Za-z0-9+/]{40}",
}
SECRETS = {nom: re.compile(m) for nom, m in SECRETS.items()}
PAUSE = 2  # secondes entre deux demandes à un même site
ORIGINE = "https://controle-monitor.example"
POIDS = {"critique": 40, "haute": 15, "moyenne": 5}


def resultat(ton, court, texte, corriger="", technique=""):
    return {"ton": ton, "court": court, "texte": texte, "corriger": corriger, "technique": technique}


async def _lire(c, url, taille=65536, **kw):
    """Une page demandée par plusieurs contrôles n'est lue qu'une fois par audit."""
    memo = c.__dict__.setdefault("lues", {})
    cle = (url, taille, repr(kw))
    if cle not in memo:
        memo[cle] = asyncio.ensure_future(lire(c, url, taille, **kw))
    return await asyncio.shield(memo[cle])


async def _fouiller(c, url, taille=65536):
    """Demande une adresse qu'aucun visiteur n'ouvre. Jamais chez un hébergeur qui a déjà réagi à ces recherches."""
    if urlsplit(url).hostname in c.evites:
        raise ValueError("recherche refusée par l'hébergeur")
    return await _lire(c, url, taille)


def _espacer():
    """Une demande à la fois par site. En rafale, un audit ressemble à une attaque : Vercel bloque alors
    Monitor dix minutes, et la surveillance avec."""
    verrous, prochaine = {}, {}

    async def attendre(q):
        h = q.url.host
        if h == "dns.google":
            return
        async with verrous.setdefault(h, asyncio.Lock()):
            await asyncio.sleep(max(0, prochaine.get(h, 0) - time.monotonic()))
            prochaine[h] = time.monotonic() + PAUSE
    return attendre


def racines(p):
    """Adresse de base du site, puis de l'API si elle est différente."""
    return list(dict.fromkeys(f"https://{urlsplit(p[g]['url']).netloc}" for g in ("site", "api") if p.get(g)))


async def _trouver(c, p, motifs):
    async def un(url, motif):
        r, corps = await _fouiller(c, url)
        return url if r.status_code == 200 and motif.search(corps) else None
    trouves = await asyncio.gather(*(un(racine + chemin, m) for racine in racines(p) for chemin, m in motifs.items()))
    return [u for u in trouves if u]


# ---------- Fuites ----------

async def fichiers(c, p):
    t = await _trouver(c, p, FICHIERS)
    return resultat("critique", "Accessibles", "Des fichiers privés de votre site peuvent être téléchargés par n'importe qui.",
                    "Faites bloquer l'accès tout de suite, puis changez tous les mots de passe et clés qu'ils contiennent.", ", ".join(t)) if t \
        else resultat("ok", "Protégés", "Vos fichiers privés et vos sauvegardes ne sont pas accessibles.")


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
    return resultat("critique", "Clé visible", "Une clé secrète est lisible par tous dans le code de vos pages.",
                    "Annulez cette clé tout de suite chez le service concerné, puis faites-la retirer de la page.", "; ".join(t)) if t \
        else resultat("ok", "Aucune", "Aucune clé secrète connue n'est visible dans votre page d'accueil.")


async def code_source(c, p):
    _, adresses = await _scripts(c, p)
    if not adresses:
        return resultat("ok", "Protégé", "Rien à contrôler sur ce site.")
    r = await asyncio.gather(*(_fouiller(c, a.split("?")[0] + ".map", 4096) for a in adresses[:6]))
    t = [a for a, (rep, corps) in zip(adresses, r, strict=False) if rep.status_code == 200 and b'"version"' in corps]
    return resultat("moyenne", "Lisible", "Le code d'origine de votre site peut être téléchargé, ce qui aide à le copier ou à chercher ses failles.",
                    "Demandez à ne plus publier les fichiers « source map ».", f"{t[0]}.map (Next.js : productionBrowserSourceMaps)") if t \
        else resultat("ok", "Protégé", "Le code d'origine du site n'est pas téléchargeable.")


async def debug(c, p):
    pages = await asyncio.gather(*(_fouiller(c, r + "/monitor-page-inexistante") for r in racines(p)))
    return resultat("critique", "Trop bavards", "Les pages d'erreur de votre site révèlent sa configuration interne.",
                    "Faites désactiver le mode de mise au point (« debug ») sur le site en ligne.", "Django : DEBUG=False") \
        if any(b"DEBUG = True" in corps for _, corps in pages) else resultat("ok", "Discrets", "Les pages d'erreur ne révèlent rien.")


async def diagnostic(c, p):
    t = await _trouver(c, p, DIAGNOSTIC)
    return resultat("moyenne", "Visibles", "Une page interne, utile aux seuls techniciens, est ouverte à tous.",
                    "Faites supprimer cette page, ou réservez-la aux administrateurs.", ", ".join(t)) if t \
        else resultat("ok", "Protégées", "Aucune page interne ouverte au public.")


async def repertoires(c, p):
    """Un dossier mal réglé affiche la liste de ses fichiers : un visiteur voit tout ce qu'il contient."""
    async def un(url):
        r, corps = await _fouiller(c, url)
        return url if r.status_code == 200 and LISTING.search(corps) else None
    t = [u for u in await asyncio.gather(*(un(racine + chemin) for racine in racines(p) for chemin in REPERTOIRES)) if u]
    return resultat("haute", "Ouverts", "Certains dossiers de votre site affichent la liste de leurs fichiers à n'importe quel visiteur.",
                    "Faites désactiver l'affichage du contenu des dossiers (« directory listing ») chez votre hébergeur.", ", ".join(t)) if t \
        else resultat("ok", "Fermés", "Les dossiers de votre site ne dévoilent pas la liste de leurs fichiers.")


async def versions(c, p):
    t = []
    for racine in racines(p):
        r, _ = await _lire(c, racine + "/")
        t += [f"{k} : {v}" for k in ("server", "x-powered-by") if (v := r.headers.get(k, "")) and (re.search(r"\d", v) or k == "x-powered-by")]
    return resultat("moyenne", "Annoncés", "Votre site annonce les logiciels qu'il utilise, ce qui aide un pirate à choisir ses attaques.",
                    "Demandez à masquer cette information.", "; ".join(dict.fromkeys(t))) if t \
        else resultat("ok", "Masqués", "Votre site n'annonce pas les logiciels qu'il utilise.")


# ---------- Portes d'entrée ----------

async def administration(c, p):
    async def un(racine):
        r, corps = await _fouiller(c, racine + "/admin/login/")
        return racine + "/admin/" if r.status_code == 200 and b"csrfmiddlewaretoken" in corps else None
    t = [u for u in await asyncio.gather(*map(un, racines(p))) if u]
    return resultat("moyenne", "Facile à trouver", "La page de connexion des administrateurs est à l'adresse habituelle, la première essayée par les robots.",
                    "Faites changer cette adresse, limitez le nombre d'essais et activez la double vérification.", ", ".join(t)) if t \
        else resultat("ok", "Non trouvée", "La page des administrateurs n'est pas à une adresse habituelle.")


async def documentation(c, p):
    t = await _trouver(c, p, DOCS)
    return resultat("moyenne", "Public", "Le mode d'emploi technique de votre site est lisible par tous : il montre où chercher des failles.",
                    "Réservez-le aux administrateurs ou faites-le désactiver.", ", ".join(t)) if t \
        else resultat("ok", "Privé", "Aucun mode d'emploi technique n'est public.")


async def cors(c, p):
    ouvert = []
    for g in ("site", "api"):
        if p.get(g):
            r, _ = await _lire(c, p[g]["url"], headers={"Origin": ORIGINE})
            if r.headers.get("access-control-allow-origin") == ORIGINE:
                ouvert.append((p[g]["url"], r.headers.get("access-control-allow-credentials") == "true"))
    if not ouvert:
        return resultat("ok", "Limité", "Un site inconnu ne peut pas utiliser la session de vos visiteurs.")
    return resultat("haute" if any(x for _, x in ouvert) else "moyenne", "Ouvert", "N'importe quel autre site peut interroger le vôtre au nom de vos visiteurs.",
                    "Demandez à n'autoriser que vos propres adresses.", f"CORS trop permissif : {ouvert[0][0]} (Django : CORS_ALLOWED_ORIGINS)")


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
    return resultat("haute", "Pas toujours", "Votre site s'ouvre aussi sans le cadenas : ce que tapent vos visiteurs peut alors être lu.",
                    "Activez chez votre hébergeur le renvoi automatique vers https.", ", ".join(clairs)) if clairs \
        else resultat("ok", "Toujours", "Vos visiteurs passent toujours par la connexion sécurisée (cadenas).")


def _accepte_ancien_tls(hote):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        x = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        x.check_hostname, x.verify_mode = False, ssl.CERT_NONE  # seul le protocole nous intéresse ici
        x.minimum_version, x.maximum_version = ssl.TLSVersion.TLSv1, ssl.TLSVersion.TLSv1_1
        x.set_ciphers("ALL:@SECLEVEL=0")
    with connecter(hote) as s:
        try:
            with x.wrap_socket(s, server_hostname=hote):
                return True
        except (ssl.SSLError, ConnectionResetError):
            return False


async def chiffrement(c, p):
    hotes = [urlsplit(r).hostname for r in racines(p)]
    vieux = [h for h, v in zip(hotes, await asyncio.gather(*(asyncio.to_thread(_accepte_ancien_tls, h) for h in hotes)), strict=True) if v]
    return resultat("moyenne", "Trop ancien", "Votre site accepte encore une ancienne protection, abandonnée car trop fragile.",
                    "Demandez à votre hébergeur de n'accepter que les versions récentes.", f"TLS 1.0 ou 1.1 accepté par {', '.join(vieux)} ; exiger TLS 1.2") if vieux \
        else resultat("ok", "Récent", "Les échanges avec vos visiteurs utilisent une protection récente.")


async def entetes(c, p):
    r, _ = await _lire(c, p["site"]["url"], follow_redirects=True)
    h, csp = r.headers, r.headers.get("content-security-policy", "")
    tous = {
        "Strict-Transport-Security": "strict-transport-security" in h, "Content-Security-Policy": bool(csp),
        "X-Content-Type-Options": "x-content-type-options" in h, "X-Frame-Options": "x-frame-options" in h or "frame-ancestors" in csp,
        "Referrer-Policy": "referrer-policy" in h, "Permissions-Policy": "permissions-policy" in h,
    }
    m = [nom for nom, present in tous.items() if not present]
    return resultat("moyenne", f"{len(tous) - len(m)} sur {len(tous)}", "Votre site n'active pas toutes les protections que proposent les navigateurs.",
                    "Demandez à votre développeur de les ajouter : c'est rapide.", f"En-têtes manquants : {', '.join(m)}") if m \
        else resultat("ok", "Complètes", "Toutes les protections des navigateurs sont activées.")


async def cookies(c, p):
    adresses = [p[g]["url"] for g in ("site", "api") if p.get(g)] + [r + "/admin/login/" for r in racines(p) if urlsplit(r).hostname not in c.evites]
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
    return resultat("moyenne", "À renforcer", "La connexion de vos utilisateurs pourrait être mieux protégée contre le vol.",
                    "Demandez à votre développeur de renforcer les cookies de connexion.", "; ".join(dict.fromkeys(pb))) if pb \
        else resultat("ok", "Protégée", "La connexion de vos utilisateurs est bien protégée." if n else "Rien à protéger sur les pages contrôlées.")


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
    return resultat("moyenne", "Imitables", "Un escroc peut envoyer des e-mails en se faisant passer pour vous.",
                    "Activez la protection de vos e-mails là où vous gérez votre nom de domaine.", f"{', '.join(m)} ; viser p=quarantine") if m \
        else resultat("ok", "Protégés", "Il est difficile d'envoyer de faux e-mails à votre nom.")


async def parefeu(c, p):
    r, _ = await _lire(c, p["site"]["url"])
    return resultat("ok", "Actif", "Un filtre arrête une partie des attaques avant votre site.") if {"cf-ray", "x-sucuri-id", "x-iinfo"} & set(r.headers) \
        else resultat("moyenne", "Non trouvé", "Aucun filtre connu ne protège votre site : les attaques lui arrivent directement.",
                      "Un service comme Cloudflare, gratuit pour un petit site, peut les filtrer.",
                      "Cloudflare : activer le proxy (nuage orange) avec SSL/TLS en « Full (strict) »")


CONTROLES = (
    ("fichiers", "Fichiers privés", fichiers), ("cles", "Clés secrètes", cles_publiees), ("debug", "Messages d'erreur", debug),
    ("https", "Connexion sécurisée", https), ("cors", "Accès depuis d'autres sites", cors), ("admin", "Page d'administration", administration),
    ("chiffrement", "Protection des échanges", chiffrement), ("entetes", "Protections du navigateur", entetes), ("cookies", "Connexion des utilisateurs", cookies),
    ("courriel", "E-mails à votre nom", courriel), ("parefeu", "Filtre contre les attaques", parefeu), ("docs", "Mode d'emploi technique", documentation),
    ("diagnostic", "Pages internes", diagnostic), ("repertoires", "Dossiers ouverts", repertoires),
    ("sources", "Code du site", code_source), ("versions", "Logiciels utilisés", versions),
)
# Ce que voit un visiteur ordinaire. Les autres contrôles cherchent des failles : réservés à qui prouve que le site est à lui.
POUR_TOUS = {"https", "entetes", "courriel", "parefeu", "versions"}


def _surveiller_filtre(evites):
    """Au premier refus, l'audit cesse toute demande à ce site : insister prolongerait le blocage de la surveillance."""
    bloques = set()

    async def avant(q):
        if q.url.host in bloques:
            raise ValueError("site bloqué pendant cet audit")

    async def apres(r):
        if filtre(r):  # sinon on noterait la page anti-robots à la place du site
            bloques.add(r.url.host)
            evites.add(r.url.host)
            raise ValueError("page anti-robots")
    return avant, apres


async def auditer(p, evites=None, seul=None):
    """`evites` : hôtes chez qui ne plus chercher de failles. Complété ici, à conserver d'un audit à l'autre.
    `seul` : identifiant du seul contrôle à refaire."""
    evites = set() if evites is None else evites
    if p.get("api") and not _meme_domaine(p):  # la preuve porte sur le domaine du site, pas sur celui d'un tiers
        p = {**p, "api": None}
    async with client(follow_redirects=False) as c:
        c.evites = evites
        avant, apres = _surveiller_filtre(evites)
        c.event_hooks = {"request": [_espacer(), avant], "response": [apres]}
        async def un(cle, nom, f):
            try:
                async with asyncio.timeout(300):
                    r = await f(c, p)
            except (httpx.HTTPError, OSError, ValueError, KeyError):  # TimeoutError est une OSError
                r = resultat("inconnu", "Inconnu", "Vérification impossible pour le moment. Nouvel essai dans quelques heures.")
            return {"id": cle, "nom": nom, **r}
        return await asyncio.gather(*(un(*x) for x in CONTROLES if (p["preuve"] or x[0] in POUR_TOUS) and seul in (None, x[0])))


def _meme_domaine(p):
    site, api = hote(p["site"]["url"]), hote(p["api"]["url"])
    return api == site or api.endswith("." + site)


async def prouver(p):
    """Cherche le code du propriétaire : fichier, balise dans la page d'accueil ou enregistrement du domaine."""
    code, racine = code_preuve(p), racines(p)[0]
    async with client(follow_redirects=False) as c:
        async def fichier():
            r, corps = await _lire(c, racine + "/monitor.txt", 200)
            return r.status_code == 200 and corps.strip() == code.encode()

        async def balise():
            r, corps = await _lire(c, racine + "/", 500_000, follow_redirects=True)
            if hote(str(r.url)) != hote(racine):
                return False  # arrivé ailleurs : la page n'est pas celle du site
            balises = re.findall(rb"<meta\b[^>]*>", corps, re.I)
            return any(b"monitor-verification" in b and code.encode() in b for b in balises)

        async def domaine():
            return any(t.strip() == f"monitor-verification={code}" for t in await _txt(c, hote(racine)))
        return True in await asyncio.gather(fichier(), balise(), domaine(), return_exceptions=True)


def completer(nouveaux, anciens):
    """Contrôle impossible cette fois : garder le dernier résultat connu, pour ne pas gonfler la note."""
    connus = {c["id"]: c for c in anciens or [] if c["ton"] != "inconnu"}
    suffixe = " (dernier résultat connu)"
    return [{**connus[c["id"]], "texte": connus[c["id"]]["texte"].removesuffix(suffixe) + suffixe}
            if c["ton"] == "inconnu" and c["id"] in connus else c for c in nouveaux]


def _echeance(cle, nom, jours, seuil, ton_seuil, grave, corriger):
    if jours is None:
        return {"id": cle, "nom": nom, **resultat("inconnu", "Inconnu", "Date non trouvée automatiquement.")}
    if jours < 0:
        return {"id": cle, "nom": nom, **resultat("critique", "Expiré", "La date est dépassée.", corriger)}
    ton = "critique" if jours <= grave else ton_seuil if jours <= seuil else "ok"
    return {"id": cle, "nom": nom, **resultat(ton, f"{jours} j", f"Valable encore {jours} jours.", "" if ton == "ok" else corriger)}


def bilan(base, p):
    """Tous les contrôles d'un site et sa note sur 100. Les contrôles inconnus ne comptent pas."""
    pid = p["id"]
    controles = base.etat(f"controles:{pid}", [])
    certificats = [j for g in ("site", "api") if (j := base.etat(f"certificat:{pid}:{g}")) is not None]
    logiciel = base.etat(f"stats:{pid}") or {}
    if controles:
        controles = controles + [
            _echeance("certificat", "Certificat du cadenas", min(certificats, default=None), SEUILS["certificat_jours"], "haute", 3,
                      "Vérifiez chez votre hébergeur que le renouvellement automatique fonctionne."),
            _echeance("domaine", "Nom de domaine", jours_domaine(base, p), SEUILS["domaine_jours"], "moyenne", 7,
                      "Renouvelez votre nom de domaine et activez le renouvellement automatique."),
            *([{"id": "django", "nom": "Version de Django", **version_django(logiciel["django"])}] if logiciel.get("django") else [])]
    note = max(0, 100 - sum(POIDS.get(c["ton"], 0) for c in controles)) if any(c["ton"] != "inconnu" for c in controles) else None
    return {"note": note, "controles": controles}


# Fin du support de sécurité, d'après djangoproject.com/download. À compléter à chaque nouvelle version.
DJANGO_FIN = {"4.2": "2026-04", "5.0": "2025-04", "5.1": "2025-12", "5.2": "2028-04", "6.0": "2027-04"}


def version_django(v, mois=None):
    serie = ".".join(v.split(".")[:2])
    fin = DJANGO_FIN.get(serie)
    if fin is None and serie.split(".")[0].isdigit() and int(serie.split(".")[0]) >= 5:
        return resultat("inconnu", v, "Version trop récente pour être vérifiée.")
    if fin is None or fin < (mois or time.strftime("%Y-%m")):
        return resultat("haute", v, f"Django {v} ne reçoit plus de correctifs de sécurité.", "Passer à Django 5.2, maintenu jusqu'en avril 2028.")
    return resultat("ok", v, f"Django {serie} reçoit des correctifs jusqu'en {fin[5:]}/{fin[:4]}.")
