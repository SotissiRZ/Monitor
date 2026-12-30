"""Analyse à la demande : demandes reçues, messages du serveur et mises en ligne, lus chez Railway.

Rien n'est enregistré : ces journaux peuvent contenir des données personnelles. Ils passent, résumés, vers le seul propriétaire du site.
"""
import asyncio
import re
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime

import httpx

from . import explications, railway
from .config import AGENT

TRANCHES = 48
LIGNES_MESSAGES = 5000
PAGES_DEMANDES = 8   # de 1 000 lignes, par version en ligne
VERSIONS = 4         # versions successives relues par service
Q_MESSAGES = """query($e:String!,$f:String,$a:String,$n:Int){ environmentLogs(environmentId:$e,filter:$f,anchorDate:$a,beforeLimit:$n){
  timestamp message severity tags{serviceId} } }"""
Q_VERSIONS = """query($i:DeploymentListInput!){ deployments(first:100,input:$i){edges{node{ id status createdAt service{id name} meta }}} }"""
STATUTS = {"SUCCESS": ("ok", "En ligne"), "SLEEPING": ("ok", "En veille"), "FAILED": ("critique", "Échec"), "CRASHED": ("critique", "Plantage"),
           "REMOVED": ("inconnu", "Remplacée"), "SKIPPED": ("inconnu", "Ignorée")}

IDENTIFIANT = re.compile(r"^(\d+|[0-9a-f]{8}-[0-9a-f-]{27}|[0-9a-f]{16,}|(?=[^/]*\d)[\w-]{24,})$", re.I)
COULEURS = re.compile(r"\x1b\[[0-9;]*m")
SECRETS = (
    (re.compile(r"(://[^/\s:@]*:)[^@\s/]+@"), r"\1•••@"),
    (re.compile(r"\b(Bearer|Basic)\s+[\w.~+/=-]{8,}", re.I), r"\1 •••"),
    (re.compile(r"""((?:password|passwd|mot_de_passe|secret|token|api[_-]?key|authorization)["']?\s*[:=]\s*["']?)(?!Bearer|Basic)[^\s"',;&}]+""", re.I), r"\1•••"),
)
VARIABLE = re.compile(r"\"[^\"]{1,80}\"|[0-9a-f]{8}-[0-9a-f-]{27}|0x[0-9a-f]+|\b[0-9a-f]{12,}\b|\d+", re.I)
BENIN = re.compile(r"\b(INFO|DEBUG|NOTICE|LOG:)", 0)
AVERTI = re.compile(r"\bWARN(ING)?\b|[a-z]Warning\b|^(Not Found|Unauthorized|Forbidden|Bad Request|Method Not Allowed)\b", re.I)
# Suite d'un message précédent : le détail d'une erreur arrive ligne par ligne.
SUITE = re.compile(r"^(\s+\S|at \S|File \"|[\]})]+[,;]?$|digest:|\[cause\]|Caused by)")
GRAVE = re.compile(r"\b(ERROR|CRITICAL|FATAL|PANIC|Traceback|Exception)\b|[a-z]Error\b")


def client():
    return httpx.AsyncClient(headers={"User-Agent": AGENT}, timeout=25)


def _iso(t):
    return datetime.fromtimestamp(t, UTC).isoformat().replace("+00:00", "Z")


def masquer(texte):
    for motif, par in SECRETS:
        texte = motif.sub(par, texte)
    return texte


def niveau(severite, message):
    """Railway classe « erreur » tout ce qui sort sur stderr, même un simple message d'information. On se fie d'abord au texte."""
    debut = message[:160]
    if GRAVE.search(debut):
        return "erreur"
    if AVERTI.search(debut):
        return "attention"
    if BENIN.search(debut):
        return "info"
    return {"error": "erreur", "err": "erreur", "fatal": "erreur", "warn": "attention", "warning": "attention"}.get((severite or "").lower(), "info")


def chemin_type(chemin):
    """/commandes/1234 et /commandes/98 sont la même page. Les paramètres, qui peuvent contenir un code secret, sont retirés."""
    return "/".join("…" if IDENTIFIANT.match(m) else m for m in chemin.split("?")[0].split("/"))[:160] or "/"


def centile(valeurs, p):
    """`valeurs` déjà triées."""
    return valeurs[int((len(valeurs) - 1) * p)] if valeurs else None


async def _projet(c, jeton):
    t = (await railway._appel(c, jeton, railway.Q_JETON))["projectToken"]
    env, versions = await asyncio.gather(
        railway._appel(c, jeton, railway.Q_ENV, e=t["environmentId"]),
        railway._appel(c, jeton, Q_VERSIONS, i={"projectId": t["projectId"], "environmentId": t["environmentId"]}))
    services = [a["node"] for a in env["environment"]["serviceInstances"]["edges"]]
    return t["environmentId"], services, [a["node"] for a in versions["deployments"]["edges"]]


def _public(service):
    d = service["domains"] or {}
    return bool(d.get("customDomains") or d.get("serviceDomains"))


def resumer_demandes(lignes, debut, fin):
    """`lignes` : (service, journal). Résume par tranche de temps et par page ; aucune adresse IP n'en sort."""
    pas = max(1, (fin - debut) / TRANCHES)
    tranches, pages, tout, robots = defaultdict(lambda: (Counter(), [])), defaultdict(lambda: (Counter(), [])), [], 0
    for service, x in lignes:
        ts, code, ms = railway.horodatage(x["timestamp"]), x["httpStatus"], x["totalDuration"] or 0
        if not debut <= ts <= fin or (x["clientUa"] or "").startswith(railway.AGENTS_MONITOR):
            continue
        if railway.SCAN.search(x["path"] or "/"):
            robots += 1
            continue
        # 499 : le visiteur est parti avant la réponse. Ce n'est ni un refus ni une panne.
        genre = "erreur" if code >= 500 else "refus" if code >= 400 and code != 499 else "ok"
        page = chemin_type(x["path"] or "/")
        for compte, durees in (tranches[min(TRANCHES - 1, int((ts - debut) / pas))], pages[service, x["method"], page]):
            compte[genre] += 1
            durees.append(ms)
        tout.append({"ts": int(ts), "service": service, "methode": x["method"], "page": page, "code": code, "ms": ms, "genre": genre})

    def bilan(compte, durees):
        durees = sorted(durees)
        return {"n": len(durees), **{g: compte[g] for g in ("ok", "refus", "erreur")},
                "p50": centile(durees, .5), "p95": centile(durees, .95), "p99": centile(durees, .99)}

    lignes_pages = [{"service": s, "methode": m, "page": p, **bilan(*v)} for (s, m, p), v in pages.items()]
    gardees = {id(x): x for tri in (lambda x: -x["n"], lambda x: -x["erreur"], lambda x: -x["p95"], lambda x: -x["refus"])
               for x in sorted(lignes_pages, key=tri)[:60]}
    tout.sort(key=lambda x: -x["ts"])
    total = Counter(x["genre"] for x in tout)
    return {
        "bilan": bilan(total, [x["ms"] for x in tout]), "robots": robots,
        "tranches": [{"ts": int(debut + i * pas), **bilan(*tranches.get(i, (Counter(), [])))} for i in range(TRANCHES)],
        "pas": int(pas), "pages": sorted(gardees.values(), key=lambda x: -x["n"]), "nb_pages": len(lignes_pages),
        "erreurs": [x for x in tout if x["genre"] == "erreur"][:100], "refus": [x for x in tout if x["genre"] == "refus"][:100],
        "lentes": sorted(tout, key=lambda x: -x["ms"])[:50], "dernieres": tout[:100],
    }


async def demandes(jeton, heures):
    fin = time.time()
    debut = fin - heures * 3600
    async with client() as c:
        _, services, versions = await _projet(c, jeton)
        a_lire = []
        for s in filter(_public, services):
            suite = sorted((v for v in versions if v["service"] and v["service"]["id"] == s["serviceId"] and v["status"] in ("SUCCESS", "SLEEPING", "REMOVED", "CRASHED")),
                           key=lambda v: v["createdAt"], reverse=True)
            jusque = fin
            for v in suite[:VERSIONS]:
                a_lire.append((s["serviceName"].strip(), v["id"], jusque))
                jusque = railway.horodatage(v["createdAt"]) + 900  # l'ancienne version répond encore pendant le remplacement
                if jusque < debut:
                    break
        lus = await asyncio.gather(*(railway.lire_journaux(c, jeton, d, debut, f, PAGES_DEMANDES) for _, d, f in a_lire))
    coupes = [min(railway.horodatage(x["timestamp"]) for x in lignes) for lignes, coupe in lus if coupe]
    if coupes:  # trop de trafic pour tout relire : ne montrer que la période complète
        debut = max(debut, *coupes)
    uniques = {x["requestId"]: (nom, x) for (nom, _, _), (lignes, _) in zip(a_lire, lus, strict=True) for x in lignes}
    return {"debut": int(debut), "fin": int(fin), "partiel": bool(coupes), "services": sorted({n for n, _, _ in a_lire}),
            **await asyncio.to_thread(resumer_demandes, uniques.values(), debut, fin)}


def _assembler(lignes, noms):
    """Recolle le détail d'une erreur à son titre. Rend [instant, service, sévérité, texte], du plus ancien au plus récent."""
    recolles, derniers = [], {}
    for x in sorted(lignes, key=lambda x: x["timestamp"]):
        ts, nom = railway.horodatage(x["timestamp"]), noms.get((x["tags"] or {}).get("serviceId"), "Autre")
        brut = COULEURS.sub("", x["message"] or "").rstrip()
        if not brut.strip():
            continue
        avant = derniers.get(nom)
        if avant and SUITE.search(brut) and ts - avant[0] < 2:
            if len(avant[3]) < 4000:
                avant[3] += "\n" + brut
            continue
        derniers[nom] = [ts, nom, x["severity"], brut.strip()]
        recolles.append(derniers[nom])
    return recolles


def resumer_messages(lignes, noms, debut, fin, choix="", service=""):
    pas = max(1, (fin - debut) / TRANCHES)
    tranches, groupes, gardes, total = defaultdict(Counter), {}, [], Counter()
    for ts, nom, severite, brut in _assembler(lignes, noms):
        if not debut <= ts <= fin or (service and nom != service):
            continue
        texte = masquer(brut)
        titre = texte.split("\n")[0]
        connu = explications.expliquer(texte)
        n = niveau(severite, titre) if not connu else "info" if connu[1] == "calme" else connu[1]
        clair = connu[2] if connu else explications.INCONNUE.get(n)
        signale = n != "info" or (connu and connu[1] == "calme")
        total[n] += 1
        tranches[min(TRANCHES - 1, int((ts - debut) / pas))][n] += 1
        if signale:
            g = groupes.setdefault((nom, n, connu[0] if connu else VARIABLE.sub("#", titre)[:200]),
                                   {"service": nom, "niveau": n, "clair": clair, "texte": titre[:300], "n": 0, "premier": ts, "dernier": ts})
            g["n"] += 1
            g["premier"] = min(g["premier"], ts)
            if ts >= g["dernier"]:
                g["dernier"], g["texte"] = ts, texte[:2000]
        if not choix or n == choix:
            gardes.append({"ts": round(ts, 3), "service": nom, "niveau": n, "clair": clair, "texte": texte[:4000]})
    gardes.sort(key=lambda x: -x["ts"])
    return {"total": {n: total[n] for n in ("erreur", "attention", "info")}, "pas": int(pas),
            "tranches": [{"ts": int(debut + i * pas), **{n: tranches[i][n] for n in ("info", "attention", "erreur")}} for i in range(TRANCHES)],
            "groupes": sorted(groupes.values(), key=lambda g: (("erreur", "attention", "info").index(g["niveau"]), -g["n"]))[:20],
            "lignes": gardes[:100], "suite": len(gardes) > 100}


async def messages(jeton, heures, choix="", service="", texte="", avant=None):
    fin = time.time()
    debut = fin - heures * 3600
    if avant:
        fin = min(fin, max(debut, avant - .001))  # la dernière ligne déjà affichée ne revient pas
    async with client() as c:
        env, services, _ = await _projet(c, jeton)
        noms = {s["serviceId"]: s["serviceName"].strip() for s in services}
        # Le texte saisi devient une phrase entre guillemets : il ne peut pas ajouter d'autre condition au filtre.
        phrase = re.sub(r'["\\\x00-\x1f]', " ", texte).strip()
        filtres = [f'"{phrase}"'] if phrase else []
        filtres += [f"@service:{i}" for i, n in noms.items() if service and n == service]
        lignes = (await railway._appel(c, jeton, Q_MESSAGES, e=env, f=" ".join(filtres), a=_iso(fin), n=LIGNES_MESSAGES))["environmentLogs"]
    partiel = len(lignes) >= LIGNES_MESSAGES
    if partiel:
        debut = max(debut, min(railway.horodatage(x["timestamp"]) for x in lignes))
    return {"debut": int(debut), "fin": int(fin), "partiel": partiel and debut > time.time() - heures * 3600 + 60, "services": sorted(noms.values()),
            **await asyncio.to_thread(resumer_messages, lignes, noms, debut, fin, choix, service)}


def regrouper_versions(versions, services, base, pid):
    """Un envoi de code met souvent plusieurs services à jour : une seule ligne, avec l'effet mesuré une heure avant et après."""
    actuelles = {(s["latestDeployment"] or {}).get("id") for s in services}
    groupes = []
    for v in sorted(versions, key=lambda v: v["createdAt"], reverse=True):
        meta, ts = v["meta"] or {}, int(railway.horodatage(v["createdAt"]))
        ton, statut = STATUTS.get(v["status"], ("inconnu", "En préparation"))
        if v["id"] in actuelles and v["status"] == "SUCCESS":
            statut = "Version actuelle"
        elif v["status"] == "SUCCESS":
            ton, statut = "inconnu", "Remplacée"
        s = {"nom": ((v["service"] or {}).get("name") or "Service").strip(), "ton": ton, "statut": statut}
        commit = meta.get("commitHash") or ""
        g = groupes[-1] if groupes else None
        if g and commit and g["commit"] == commit[:7] and g["ts"] - ts < 1800:
            if s["nom"] not in {x["nom"] for x in g["services"]}:  # relancé plusieurs fois : le dernier essai compte
                g["services"].append(s)
            continue
        groupes.append({"ts": ts, "commit": commit[:7], "branche": meta.get("branch") or "", "services": [s],
                        "titre": masquer((meta.get("commitMessage") or "").strip().split("\n")[0][:160])})

    def moyenne(nom, a, b):
        return base.un("SELECT AVG(valeur) FROM series WHERE plateforme=? AND service='' AND nom=? AND ts BETWEEN ? AND ?", pid, nom, a, b)

    for g in groupes:
        # Dix minutes laissées de côté après l'envoi : la construction et le remplacement ne reflètent pas la nouvelle version.
        g["effet"] = {nom: [moyenne(nom, g["ts"] - 3600, g["ts"]), moyenne(nom, g["ts"] + 600, g["ts"] + 4200)] for nom in ("p95", "pct_5xx")}
    return groupes


async def versions(base, pid, jeton):
    async with client() as c:
        _, services, liste = await _projet(c, jeton)
    return {"versions": regrouper_versions(liste, services, base, pid)[:40]}
