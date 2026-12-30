"""Collecte Railway : ressources, disques, déploiements et journaux d'accès, avec un jeton de projet par plateforme."""
import hashlib
import math
import re
import secrets
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx

from .config import AGENT

URL = "https://backboard.railway.com/graphql/v2"
PAR_PAGE = 1000
PAGES_MAX = 30
HISTORIQUE = 7 * 86400  # rattrapé au premier branchement, si Railway l'a gardé
FENETRE = 900
PERIODE = 300  # secondes entre deux collectes

Q_JETON = "{ projectToken { projectId environmentId } }"
Q_ENV = """query($e:String!){ environment(id:$e){
  serviceInstances{edges{node{ serviceId serviceName latestDeployment{id status}
    domains{customDomains{domain} serviceDomains{domain}} }}}
  volumeInstances{edges{node{ serviceId currentSizeMB sizeMB }}} } }"""
Q_METRIQUES = """query($e:String!,$d:DateTime!){ metrics(environmentId:$e,startDate:$d,sampleRateSeconds:60,
  groupBy:[SERVICE_ID],measurements:[CPU_USAGE,CPU_LIMIT,MEMORY_USAGE_GB,MEMORY_LIMIT_GB]){
  measurement tags{serviceId} values{ts value} } }"""
Q_LOGS = """query($d:String!,$a:String!,$n:Int){ httpLogs(deploymentId:$d,anchorDate:$a,beforeLimit:$n){
  requestId timestamp host path method httpStatus srcIp clientUa totalDuration } }"""

AGENTS_MONITOR = (AGENT, "ZSR-Monitor/")  # nos propres contrôles, et leur ancien nom
ROBOT = re.compile(r"bot|crawl|spider|slurp|curl|wget|python|httpx|go-http|scan|monitor|preview|headless|facebookexternalhit|node|axios|undici|okhttp", re.I)
FICHIER = re.compile(r"^/(_next|static|assets|media|api|\.well-known)/|\.[a-z0-9]{2,5}$", re.I)
SCAN = re.compile(
    r"/\.(env|git|aws|ssh|svn|ds_store)|/wp-|xmlrpc|phpmyadmin|\.php\b|/etc/passwd|\.\./|%2e%2e|/actuator|/cgi-bin|"
    r"/(backup|dump|db)\.(sql|zip|sqlite3?)|union(\s|%20|\+)+select|<script|%3cscript|\$\{jndi", re.I)
CONNEXION = re.compile(r"/(login|connexion|signin|google|token|otp/verify|phone/verify-otp)/?$", re.I)


class ErreurRailway(Exception):
    pass


async def _appel(c, jeton, requete, **variables):
    try:
        r = await c.post(URL, headers={"Project-Access-Token": jeton}, json={"query": requete, "variables": variables})
        corps = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise ErreurRailway(f"API Railway injoignable ({type(e).__name__})") from None
    if corps.get("errors"):
        raise ErreurRailway(str(corps["errors"][0].get("message", "erreur inconnue"))[:120])
    if not corps.get("data"):
        raise ErreurRailway(f"réponse Railway inattendue (HTTP {r.status_code})")
    return corps["data"]


def horodatage(texte):
    # Railway donne des nanosecondes, Python s'arrête aux microsecondes.
    return datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", texte).replace("Z", "+00:00")).timestamp()


def echec_connexion(log):
    if log["method"] != "POST" or not CONNEXION.search(log["path"].split("?")[0]):
        return False
    # L'admin Django renvoie 200 quand le mot de passe est faux, 302 quand il est bon.
    if "/admin/" in log["path"]:
        return log["httpStatus"] == 200
    return log["httpStatus"] in (400, 401, 403, 429)


class Memoire:
    """Requêtes des 15 dernières minutes, en mémoire seulement : elles contiennent des adresses IP."""

    def __init__(self):
        self.evenements = defaultdict(list)

    def recents(self, pid):
        limite = time.time() - FENETRE
        return [e for e in self.evenements.get(pid, []) if e[0] >= limite]


async def lire_journaux(c, jeton, deploiement, depuis, fin):
    """Remonte le temps page par page. Rend les lignes et un indicateur : a-t-on dû s'arrêter avant `depuis` ?

    Sans date d'ancrage, l'API ne rend que la dernière minute.
    """
    lignes, ancre = {}, fin
    for _ in range(PAGES_MAX):
        page = (await _appel(c, jeton, Q_LOGS, d=deploiement, a=datetime.fromtimestamp(ancre, UTC).isoformat().replace("+00:00", "Z"), n=PAR_PAGE))["httpLogs"]
        nouvelles = {x["requestId"]: x for x in page if x["requestId"] not in lignes}
        lignes |= nouvelles
        if not nouvelles or len(page) < PAR_PAGE:
            return list(lignes.values()), False
        ancre = min(horodatage(x["timestamp"]) for x in page)
        if ancre <= depuis:
            return list(lignes.values()), False
    return list(lignes.values()), True


def analyser(base, mem, plateforme, logs, depuis, fin):
    """Range les requêtes de ]depuis, fin] par tranche de 5 minutes et met à jour visiteurs, pages et événements récents.

    Les deux bornes tombent sur une tranche entière : chacune est comptée une seule fois, même après un redémarrage.
    """
    pid = plateforme["id"]
    hote_site = urlsplit(plateforme["site"]["url"]).hostname.removeprefix("www.")
    aujourdhui = time.strftime("%Y-%m-%d", time.localtime(fin))
    sel = base.etat("sel")
    if not sel or sel["jour"] != aujourdhui:  # sel jeté chaque jour : une empreinte ne permet pas de suivre quelqu'un
        sel = {"jour": aujourdhui, "sel": secrets.token_hex(16)}
        base.poser("sel", sel)
    tranches, pages, visites, recents = defaultdict(lambda: (Counter(), [])), Counter(), set(), []
    for log in logs:
        ts = horodatage(log["timestamp"])
        ua, chemin, ip, code = log["clientUa"] or "", log["path"] or "/", log["srcIp"] or "?", log["httpStatus"]
        if ua.startswith(AGENTS_MONITOR):
            continue
        nu = chemin.split("?")[0]
        genre = "scan" if SCAN.search(chemin) else "connexion" if echec_connexion({**log, "path": chemin}) else "requete"
        recents.append((ts, genre, ip, nu[:120], code))
        if not depuis < ts <= fin:
            continue
        classes, durees = tranches[math.ceil(ts / PERIODE) * PERIODE]
        classes[f"{code // 100}xx"] += 1
        if genre != "requete":
            classes[f"attaque_{genre}"] += 1
        durees.append(log["totalDuration"] or 0)
        if ua and not ROBOT.search(ua) and genre == "requete" and log["method"] == "GET" and code < 400 \
                and (log["host"] or "").removeprefix("www.") == hote_site and not FICHIER.search(nu):
            jour = time.strftime("%Y-%m-%d", time.localtime(ts))
            visites.add((jour, pid, hashlib.sha256(f"{sel['sel']}|{jour}|{pid}|{ip}|{ua}".encode()).hexdigest()[:16]))
            pages[jour, nu[:120]] += 1
    mem.evenements[pid] = sorted(e for e in recents if e[0] >= time.time() - FENETRE)
    for v in visites:
        base.ecrire("INSERT OR IGNORE INTO visites VALUES(?,?,?)", *v)
    for (jour, chemin), n in pages.items():
        base.ecrire("INSERT INTO pages VALUES(?,?,?,?) ON CONFLICT DO UPDATE SET n=n+excluded.n", jour, pid, chemin, n)

    def serie(ts, nom, valeur):
        base.ecrire("INSERT INTO series VALUES(?,?,?,?,?)", ts, pid, "", nom, valeur)

    for ts in range(depuis + PERIODE, fin + 1, PERIODE):  # une tranche vide compte zéro requête, ce n'est pas un trou
        classes, durees = tranches.get(ts, (Counter(), []))
        total = len(durees)
        for nom in ("2xx", "3xx", "4xx", "5xx", "attaque_connexion", "attaque_scan"):
            serie(ts, nom, classes[nom])
        serie(ts, "trafic", total / (PERIODE / 60))
        for nom in ("4xx", "5xx"):
            serie(ts, f"pct_{nom}", 100 * classes[nom] / total if total else 0)
        if durees:
            serie(ts, "p95", sorted(durees)[int(total * 0.95)])


async def verifier_jeton(jeton):
    async with httpx.AsyncClient(headers={"User-Agent": AGENT}, timeout=15) as c:
        await _appel(c, jeton, Q_JETON)


async def collecter(base, mem, plateforme, jeton):
    pid, ts = plateforme["id"], int(time.time())

    def serie(service, nom, valeur):
        base.ecrire("INSERT INTO series VALUES(?,?,?,?,?)", ts, pid, service, nom, valeur)

    async with httpx.AsyncClient(headers={"User-Agent": AGENT}, timeout=25) as c:
        env_id = (await _appel(c, jeton, Q_JETON))["projectToken"]["environmentId"]
        environnement = (await _appel(c, jeton, Q_ENV, e=env_id))["environment"]
        debut = datetime.fromtimestamp(ts - 600, UTC).isoformat()
        metriques = (await _appel(c, jeton, Q_METRIQUES, e=env_id, d=debut))["metrics"]
        disques = {v["node"]["serviceId"]: v["node"] for v in environnement["volumeInstances"]["edges"]}
        valeurs = defaultdict(dict)
        for m in metriques:
            if m["values"]:
                valeurs[m["tags"]["serviceId"]][m["measurement"]] = max(m["values"], key=lambda v: v["ts"])["value"]

        fin = int(ts - 30) // PERIODE * PERIODE  # les journaux arrivent avec quelques secondes de retard
        repere = base.etat(f"journaux:{pid}")
        depuis = max(repere or 0, fin - HISTORIQUE)
        services, journaux, tronque = [], [], False
        for arete in environnement["serviceInstances"]["edges"]:
            n = arete["node"]
            v, dep, disque = valeurs[n["serviceId"]], n["latestDeployment"] or {}, disques.get(n["serviceId"])

            def pct(a, b):
                return round(100 * a / b, 2) if a is not None and b else None

            s = {
                "nom": n["serviceName"], "deploiement": dep.get("id"), "statut": dep.get("status"),
                "cpu": pct(v.get("CPU_USAGE"), v.get("CPU_LIMIT")),
                "memoire": pct(v.get("MEMORY_USAGE_GB"), v.get("MEMORY_LIMIT_GB")),
                "memoire_mo": round(v["MEMORY_USAGE_GB"] * 1000) if v.get("MEMORY_USAGE_GB") is not None else None,
                "disque": pct(disque["currentSizeMB"], disque["sizeMB"]) if disque else None,
            }
            services.append(s)
            for nom in ("cpu", "memoire", "disque"):
                if s[nom] is not None:
                    serie(s["nom"], nom, s[nom])
            domaines = n["domains"] or {}
            if dep.get("id") and (domaines.get("customDomains") or domaines.get("serviceDomains")):
                # Au moins 15 minutes, pour retrouver les événements récents après un redémarrage.
                logs, coupe = await lire_journaux(c, jeton, dep["id"], min(depuis, ts - FENETRE), ts)
                journaux += logs
                tronque |= coupe
    if journaux and (repere is None or tronque):  # avant la première ligne connue, ne pas inventer un trafic nul
        depuis = max(depuis, int(min(horodatage(x["timestamp"]) for x in journaux)) // PERIODE * PERIODE)
    with base.transaction():
        analyser(base, mem, plateforme, journaux, depuis, fin)
        base.poser(f"journaux:{pid}", fin)
    return {"services": services, "tronque": tronque}
