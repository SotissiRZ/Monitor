"""Collecte Railway : ressources, disques, déploiements et journaux d'accès, avec un jeton de projet par plateforme."""
import hashlib
import re
import secrets
import time
from collections import Counter, defaultdict, deque
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx

from .config import AGENT

URL = "https://backboard.railway.com/graphql/v2"
LIMITE_LOGS = 1000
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
Q_LOGS = """query($d:String!,$n:Int){ httpLogs(deploymentId:$d,limit:$n){
  requestId timestamp host path method httpStatus srcIp clientUa totalDuration } }"""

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
    """Événements récents, en mémoire seulement."""

    def __init__(self):
        self.vus = deque(maxlen=20000)
        self.vus_set = set()
        self.evenements = defaultdict(deque)
        self.depuis = {}

    def nouveau(self, rid):
        if rid in self.vus_set:
            return False
        if len(self.vus) == self.vus.maxlen:
            self.vus_set.discard(self.vus[0])
        self.vus.append(rid)
        self.vus_set.add(rid)
        return True

    def recents(self, pid):
        file, limite = self.evenements[pid], time.time() - FENETRE
        while file and file[0][0] < limite:
            file.popleft()
        return list(file)


def analyser(base, mem, plateforme, logs, maintenant=None):
    """Transforme des lignes de journal en trafic, visiteurs et événements de sécurité."""
    maintenant = maintenant or time.time()
    pid = plateforme["id"]
    hote_site = urlsplit(plateforme["site"]["url"]).hostname.removeprefix("www.")
    jour = time.strftime("%Y-%m-%d", time.localtime(maintenant))
    sel = base.etat("sel")
    if not sel or sel["jour"] != jour:  # sel jeté chaque jour : une empreinte ne permet pas de suivre quelqu'un
        sel = {"jour": jour, "sel": secrets.token_hex(16)}
        base.poser("sel", sel)
    if pid not in mem.depuis:  # après un redémarrage, ne pas recompter ce que le processus précédent a déjà enregistré
        mem.depuis[pid] = base.un("SELECT MAX(ts) FROM series WHERE plateforme=? AND nom='2xx'", pid) or maintenant - PERIODE
    classes, durees, pages = Counter(), [], Counter()
    for log in logs:
        ts = horodatage(log["timestamp"])
        # Au premier passage, l'API rend aussi d'anciennes lignes : ne garder que la fenêtre utile.
        if ts < maintenant - FENETRE or not mem.nouveau(log["requestId"]):
            continue
        ua, chemin, ip, code = log["clientUa"] or "", log["path"] or "/", log["srcIp"] or "?", log["httpStatus"]
        if ua.startswith("ZSR-Monitor"):
            continue
        log = {**log, "path": chemin}
        genre = "scan" if SCAN.search(chemin) else "connexion" if echec_connexion(log) else "requete"
        mem.evenements[pid].append((ts, genre, ip, chemin.split("?")[0][:120], code))
        if ts <= mem.depuis[pid]:
            continue
        classes[f"{code // 100}xx"] += 1
        durees.append(log["totalDuration"] or 0)
        nu = chemin.split("?")[0]
        humain = ua and not ROBOT.search(ua)
        if humain and genre == "requete" and log["method"] == "GET" and code < 400 \
                and (log["host"] or "").removeprefix("www.") == hote_site and not FICHIER.search(nu):
            empreinte = hashlib.sha256(f"{sel['sel']}|{pid}|{ip}|{ua}".encode()).hexdigest()[:16]
            base.ecrire("INSERT OR IGNORE INTO visites VALUES(?,?,?)", jour, pid, empreinte)
            pages[nu[:120]] += 1
    mem.evenements[pid] = deque(sorted(mem.evenements[pid]))
    for chemin, n in pages.items():
        base.ecrire("INSERT INTO pages VALUES(?,?,?,?) ON CONFLICT DO UPDATE SET n=n+excluded.n", jour, pid, chemin, n)
    return classes, durees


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

        services, tous, durees, tronque = [], Counter(), [], False
        for arete in environnement["serviceInstances"]["edges"]:
            n = arete["node"]
            v, dep, disque = valeurs[n["serviceId"]], n["latestDeployment"] or {}, disques.get(n["serviceId"])

            def pct(a, b):
                return round(100 * a / b, 1) if a is not None and b else None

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
                logs = (await _appel(c, jeton, Q_LOGS, d=dep["id"], n=LIMITE_LOGS))["httpLogs"]
                classes, d = analyser(base, mem, plateforme, logs)
                tous += classes
                durees += d
                tronque |= sum(classes.values()) >= LIMITE_LOGS
    for nom in ("2xx", "3xx", "4xx", "5xx"):
        serie("", nom, tous[nom])
    total = sum(tous.values())
    serie("", "trafic", total / (PERIODE / 60))
    for nom in ("4xx", "5xx"):
        serie("", f"pct_{nom}", 100 * tous[nom] / total if total else 0)
    if durees:
        serie("", "p95", sorted(durees)[int(len(durees) * 0.95)])
    return {"services": services, "tronque": tronque}
