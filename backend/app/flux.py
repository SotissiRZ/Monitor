"""Trafic réseau d'un site hébergé chez Railway : volumes échangés, connexions vers l'extérieur, portes ouvertes.

Seuls les volumes sont conservés. Les adresses contactées sont lues à la demande ; une alerte n'en garde que des exemples.
"""
import asyncio
import ipaddress
import re
import time
from collections import Counter, defaultdict

from . import railway
from .analyse import TRANCHES, _iso, client

PERIODE, FENETRE, HISTORIQUE, REPRISE = 300, 900, 7 * 86400, 86400
LIGNES, PAGES = 5000, 4
# Le compteur de volumes de Railway oublie les pages envoyées aux visiteurs : on additionne donc les connexions elles-mêmes.
DEHORS = ("internet", "edge_proxy")
Q_FLUX = """query($e:String!,$a:String!,$b:String,$n:Int){ networkFlowLogs(environmentId:$e,anchorDate:$a,beforeDate:$b,beforeLimit:$n){
  captureEnd direction peerKind l4Protocol srcAddr dstAddr srcPort dstPort byteCount serviceId } }"""
Q_NOMS = """query($e:String!,$a:String!,$b:String,$n:Int){ dnsQueryLogs(environmentId:$e,anchorDate:$a,beforeDate:$b,beforeLimit:$n){
  qname answers serviceId } }"""

BASES = {5432: "PostgreSQL", 3306: "MySQL", 6379: "Redis", 27017: "MongoDB", 9200: "Elasticsearch", 1433: "SQL Server"}
USAGES = {443: "Site ou service sécurisé", 80: "Site non sécurisé", 53: "Annuaire des adresses", 123: "Mise à l'heure", 25: "Envoi direct d'e-mails",
          465: "Envoi d'e-mails", 587: "Envoi d'e-mails", 22: "Accès à distance", **{p: f"Base de données {n}" for p, n in BASES.items()}}
# Un site web n'a pas de raison d'appeler ces ports.
SUSPECTS = {23: "prise de contrôle à distance", 445: "partage de fichiers Windows", 6667: "messagerie de pirates (IRC)",
            **dict.fromkeys((3333, 14444, 45700), "fabrication de cryptomonnaie")}
MINAGE = re.compile(r"minexmr|supportxmr|moneroocean|nanopool|2miners|c3pool|hashvault|herominers|xmrpool|nicehash|unmineable|stratum\+?", re.I)
CONNEXIONS_SUSPECTES, ADRESSES_BALAYEES, SERVEURS_EMAIL = 3, 30, 5


def publique(adresse):
    try:
        ip = ipaddress.ip_address(adresse)
    except ValueError:
        return False
    return ip.is_global and not ip.is_multicast


def sortants(flux):
    """Connexions ouvertes par le site vers Internet. Une réponse à un visiteur part d'un petit port vers un grand : elle ne compte pas."""
    for x in flux:
        if x["direction"] == "egress" and publique(x["dstAddr"]) and (x["l4Protocol"] == "icmp" or (x["srcPort"] or 0) > (x["dstPort"] or 0)):
            yield x


def suspects(flux, noms_demandes, services):
    """Signes qu'un serveur a été détourné : [{service, genre, detail}]."""
    ports, trouves = defaultdict(list), []
    for x in sortants(flux):
        if x["l4Protocol"] != "icmp":
            ports[services.get(x["serviceId"], "Autre"), x["dstPort"]].append(x["dstAddr"])
    for (service, port), adresses in ports.items():
        n = len(set(adresses))
        if port in SUSPECTS and len(adresses) >= CONNEXIONS_SUSPECTES:
            trouves.append({"service": service, "genre": "port", "detail": f"{service} contacte {adresses[0]} sur le port {port} : {SUSPECTS[port]}"})
        elif port == 25 and n >= SERVEURS_EMAIL:
            trouves.append({"service": service, "genre": "email", "detail": f"{service} envoie des e-mails directement à {n} serveurs différents"})
        elif port not in (53, 80, 443, 123) and n >= ADRESSES_BALAYEES:
            trouves.append({"service": service, "genre": "balayage", "detail": f"{service} essaie {n} adresses différentes sur le port {port}"})
    mineurs = {(services.get(x["serviceId"], "Autre"), x["qname"]) for x in noms_demandes if MINAGE.search(x["qname"] or "")}
    trouves += [{"service": s, "genre": "minage", "detail": f"{s} contacte {nom}, un service de cryptomonnaie"} for s, nom in sorted(mineurs)]
    return trouves


async def _environnement(c, jeton):
    e = (await railway._appel(c, jeton, railway.Q_JETON))["projectToken"]["environmentId"]
    services = [a["node"] for a in (await railway._appel(c, jeton, railway.Q_ENV, e=e))["environment"]["serviceInstances"]["edges"]]
    return e, services


async def lire(c, jeton, e, debut, fin):
    """Connexions de ]debut, fin], de la plus récente à la plus ancienne, et l'instant depuis lequel la lecture est complète."""
    lignes, ancre = {}, fin
    for _ in range(PAGES):
        page = (await railway._appel(c, jeton, Q_FLUX, e=e, a=_iso(ancre), b=_iso(debut), n=LIGNES))["networkFlowLogs"]
        for x in page:
            x["ts"] = railway.horodatage(x["captureEnd"])
            if debut < x["ts"] <= fin:
                lignes[tuple(x.values())] = x  # une ligne à la limite de deux pages ne compte qu'une fois
        if len(page) < LIGNES:
            return list(lignes.values()), debut
        ancre = min(x["ts"] for x in page)
    return list(lignes.values()), ancre


async def _portes(c, jeton, e, services):
    """Accès TCP ouverts sur Internet, en une seule demande."""
    if not services:
        return []
    corps = " ".join(f's{i}:tcpProxies(environmentId:$e,serviceId:"{s["serviceId"]}"){{applicationPort proxyPort domain deletedAt}}' for i, s in enumerate(services))
    r = await railway._appel(c, jeton, f"query($e:String!){{ {corps} }}", e=e)
    return [{"service": s["serviceName"].strip(), "port": x["applicationPort"], "base": BASES.get(x["applicationPort"], "")}
            for i, s in enumerate(services) for x in r.get(f"s{i}") or [] if not x.get("deletedAt")]


def volumes(flux, noms, debut, fin, complet):
    """Mo échangés avec l'extérieur : {(instant, service, sens): Mo}. Une période lue en partie est complétée en proportion."""
    total = Counter()
    for x in flux:
        if x["peerKind"] in DEHORS and x["serviceId"] in noms:
            total[int(-(-x["ts"] // PERIODE) * PERIODE), noms[x["serviceId"]], "envoye" if x["direction"] == "egress" else "recu"] += (x["byteCount"] or 0) / 1e6
    if complet <= debut:
        return total
    lu = max(fin - complet, 1)
    juste = Counter()
    for (_, service, sens), v in total.items():
        for ts in range(int(debut) + PERIODE, int(fin) + 1, PERIODE):
            juste[ts, service, sens] += v * PERIODE / lu
    return juste


async def relever(base, pid, jeton):
    """Toutes les 5 minutes : volumes enregistrés, connexions des 15 dernières minutes examinées."""
    maintenant = int(time.time())
    fin = (maintenant - 60) // PERIODE * PERIODE  # les dernières connexions arrivent avec un peu de retard
    depuis = max(base.etat(f"volumes:{pid}") or 0, fin - REPRISE)
    async with client() as c:
        e, services = await _environnement(c, jeton)
        noms = {s["serviceId"]: s["serviceName"].strip() for s in services}
        (recents, _), demandes, portes = await asyncio.gather(
            lire(c, jeton, e, maintenant - FENETRE, maintenant),
            railway._appel(c, jeton, Q_NOMS, e=e, a=_iso(maintenant), b=_iso(maintenant - FENETRE), n=LIGNES), _portes(c, jeton, e, services))
        heures = [(t, min(t + 3600, fin)) for t in range(depuis, fin, 3600)]
        mesures = []
        for i in range(0, len(heures), 4):  # quatre lectures à la fois : une journée à rattraper ne doit pas gêner l'hébergeur
            lot = heures[i:i + 4]
            for (a, b), (flux, complet) in zip(lot, await asyncio.gather(*(lire(c, jeton, e, a, b) for a, b in lot)), strict=True):
                mesures += volumes(flux, noms, a, b, complet).items()
    with base.transaction():
        for (ts, service, sens), v in mesures:
            base.ecrire("INSERT INTO series VALUES(?,?,?,?,?)", ts, pid, service, sens, round(v, 6))
        base.poser(f"volumes:{pid}", max(fin, depuis))
        base.poser(f"flux:{pid}", {"ts": maintenant, "portes": portes, "suspects": suspects(recents, demandes["dnsQueryLogs"], noms)})


def record(base, pid, nom, maintenant, facteur=1):
    """(total des 15 dernières minutes connues, plus fort quart d'heure de la semaine, heures d'historique)."""
    lignes = base.lire("SELECT ts/300 t, SUM(valeur) v FROM series WHERE plateforme=? AND nom=? AND ts>? GROUP BY t", pid, nom, maintenant - HISTORIQUE)
    if not lignes:
        return 0, 0, 0
    valeurs = {r["t"]: r["v"] * facteur for r in lignes}
    recent = maintenant // 300
    def quart(t):
        return sum(valeurs.get(t - i, 0) for i in range(3))
    # Les 6 dernières heures ne servent pas de référence : une attaque qui dure ne doit pas devenir « normale ».
    anciens = [t for t in valeurs if t < recent - 72]
    return max(quart(recent - i) for i in range(3)), max((quart(t) for t in anciens), default=0), (recent - min(valeurs)) / 12


async def vue(base, pid, jeton, heures):
    """Page « Réseau » : volumes de la période, contacts de la dernière heure."""
    maintenant = time.time()
    debut = maintenant - heures * 3600
    async with client() as c:
        e, services = await _environnement(c, jeton)
        noms = {s["serviceId"]: s["serviceName"].strip() for s in services}
        (flux, complet), demandes, portes = await asyncio.gather(
            lire(c, jeton, e, maintenant - 3600, maintenant),
            railway._appel(c, jeton, Q_NOMS, e=e, a=_iso(maintenant), b=_iso(maintenant - 3600), n=LIGNES), _portes(c, jeton, e, services))
    demandes = demandes["dnsQueryLogs"]
    adresses = {a: x["qname"] for x in demandes for a in x["answers"] or []}
    contacts = defaultdict(Counter)
    for x in sortants(flux):
        port = None if x["l4Protocol"] == "icmp" else x["dstPort"]
        contacts[noms.get(x["serviceId"], "Autre"), x["dstAddr"], port].update(n=1, octets=x["byteCount"] or 0)
    pas = max(PERIODE, (maintenant - debut) / TRANCHES)
    tranches, par_service = defaultdict(Counter), defaultdict(Counter)
    for r in base.lire("SELECT ts, service, nom, valeur FROM series WHERE plateforme=? AND nom IN ('recu','envoye') AND ts>?", pid, debut):
        tranches[int((r["ts"] - debut) / pas)][r["nom"]] += r["valeur"]
        par_service[r["service"]][r["nom"]] += r["valeur"]
    nb = int((maintenant - debut) / pas)
    publics = {s["serviceName"].strip() for s in services if (s["domains"] or {}).get("customDomains") or (s["domains"] or {}).get("serviceDomains")}
    alertes = suspects(flux, demandes, noms)
    return {
        "tranches": [{"ts": int(debut + i * pas), "recu": tranches[i]["recu"], "envoye": tranches[i]["envoye"]} for i in range(nb)],
        "services": [{"nom": n, "recu": par_service[n]["recu"], "envoye": par_service[n]["envoye"], "public": n in publics,
                      "portes": [p for p in portes if p["service"] == n]} for n in sorted(noms.values(), key=lambda n: -sum(par_service[n].values()))],
        "contacts": [{"service": s, "adresse": a, "nom": adresses.get(a, ""), "n": v["n"], "octets": v["octets"],
                      "usage": "Test de connexion" if port is None else USAGES.get(port, f"Port {port}"),
                      "suspect": port in SUSPECTS or bool(MINAGE.search(adresses.get(a, "")))}
                     for (s, a, port), v in sorted(contacts.items(), key=lambda kv: -kv[1]["octets"])[:50]],
        "nb_contacts": len({a for _, a, _ in contacts}), "suspects": alertes, "partiel": complet > maintenant - 3600,
    }
