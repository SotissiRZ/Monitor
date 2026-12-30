"""Séries temporelles du tableau de bord : résolution adaptée à la durée, statistiques sur les valeurs brutes."""
from . import plateformes
from .config import SEUILS
from .railway import PERIODE

PAS = (60, 300, 900, 1800, 3600, 10800, 21600, 43200)
POINTS = 320


def choisir_pas(duree, minimum=60):
    return next((p for p in PAS if p >= minimum and duree / p <= POINTS), PAS[-1])


def _graphe(base, gid, titre, unite, pas, sources, seuil=None):
    """`sources` : {nom: (requête rendant ts et v, paramètres)}. SQLite agrège ; une moyenne seule cacherait les pics,
    d'où le minimum et le maximum de chaque tranche. Un trou dans les relevés reste un trou sur la courbe."""
    paniers, stats = {}, {}
    for nom, (sql, args) in sources.items():
        paniers[nom] = {r["b"]: r for r in base.lire(
            f"SELECT ts/{pas}*{pas} b, COUNT(v) n, AVG(v) moy, MIN(v) min, MAX(v) max FROM ({sql}) GROUP BY b", *args)}
        pleins = [r for r in paniers[nom].values() if r["n"]]
        n = sum(r["n"] for r in pleins)
        stats[nom] = {
            "min": min(r["min"] for r in pleins), "max": max(r["max"] for r in pleins),
            "moy": sum(r["moy"] * r["n"] for r in pleins) / n,
            "p95": base.un(f"SELECT v FROM ({sql}) WHERE v IS NOT NULL ORDER BY v LIMIT 1 OFFSET ?", *args, int((n - 1) * 0.95)),
        } if n else None

    temps, precedent = [], None
    for ts in sorted({t for p in paniers.values() for t in p}):
        if precedent is not None and ts - precedent > 2.5 * pas:
            temps.append(precedent + pas)
        temps.append(ts)
        precedent = ts

    def colonne(panier, champ):
        return [round(v, 2) if (v := panier.get(t, {}).get(champ)) is not None else None for t in temps]

    return {
        "id": gid, "titre": titre, "unite": unite, "seuil": seuil, "pas": pas, "temps": temps,
        "series": [{"nom": nom, "stats": stats[nom], **{c: colonne(p, c) for c in ("moy", "min", "max")}} for nom, p in paniers.items()],
    }


def _railway(base, pid, debut, fin):
    pas = choisir_pas(fin - debut, PERIODE)
    une = "SELECT ts, valeur v FROM series WHERE plateforme=? AND nom=? AND service=? AND ts BETWEEN ? AND ?"

    def globale(nom):
        return une, (pid, nom, "", debut, fin)

    yield _graphe(base, "trafic", "Activité du site", "par min", pas, {"Pages et données demandées": globale("trafic")})
    yield _graphe(base, "erreurs", "Demandes qui échouent", "%", pas,
                  {"Panne du serveur": globale("pct_5xx"), "Page introuvable ou refusée": globale("pct_4xx")}, SEUILS["erreurs_5xx_pct"])
    yield _graphe(base, "attaques", "Tentatives suspectes (par 5 min)", "", pas,
                  {"Connexions ratées": globale("attaque_connexion"), "Recherche de failles": globale("attaque_scan")})
    yield _graphe(base, "p95", "Attente réelle des visiteurs", "ms", pas, {"95 % attendent moins de": globale("p95")})
    for nom, titre, unite in (("cpu", "Puissance utilisée", "%"), ("memoire", "Mémoire utilisée", "%"), ("disque", "Espace de stockage utilisé", "%"),
                              ("recu", "Données reçues (par 5 min)", "Mo"), ("envoye", "Données envoyées (par 5 min)", "Mo")):
        services = [r["service"] for r in base.lire(
            "SELECT DISTINCT service FROM series WHERE plateforme=? AND nom=? AND ts BETWEEN ? AND ? ORDER BY service", pid, nom, debut, fin)]
        yield _graphe(base, nom, titre, unite, pas, {s: (une, (pid, nom, s, debut, fin)) for s in services}, *([SEUILS["ressource_pct"]] if unite == "%" else []))


def construire(base, p, debut, fin):
    pid = p["id"]
    mesures, dispo, echecs = {}, {}, set()
    pas = choisir_pas(fin - debut)
    for cible, _, genre, _ in plateformes.adresses(p):
        nom = {"site": "Site", "api": "Serveur"}[genre]
        periode = (cible, debut, fin)
        ou = "FROM mesures WHERE cible=? AND ts BETWEEN ? AND ?"
        mesures[nom] = (f"SELECT ts, CASE WHEN ok THEN ms END v {ou}", periode)
        dispo[nom] = base.un(f"SELECT 100.0*SUM(ok)/COUNT(*) {ou}", *periode)
        echecs |= {r["b"] for r in base.lire(f"SELECT DISTINCT ts/{pas}*{pas} b {ou} AND ok=0", *periode)}
    graphes = [_graphe(base, "reponse", "Vitesse de réponse", "ms", pas, mesures, SEUILS["lenteur_ms"])]
    if p["jeton"]:
        graphes += [g for g in _railway(base, pid, debut, fin) if g["temps"]]
    if p["stats"]:
        def comptes(nom):
            return "SELECT ts, valeur v FROM series WHERE plateforme=? AND nom=? AND service='' AND ts BETWEEN ? AND ?", (pid, nom, debut, fin)
        pas_stats = choisir_pas(fin - debut, PERIODE)
        graphes += [g for g in (
            _graphe(base, "utilisateurs", "Comptes utilisateurs", "", pas_stats, {"Total": comptes("utilisateurs")}),
            _graphe(base, "mouvement", "Utilisateurs sur les dernières 24 h", "", pas_stats, {"Connectés": comptes("connectes"), "Inscrits": comptes("inscrits")}),
        ) if g["temps"]]
    return {
        "debut": debut, "fin": fin, "disponibilite": dispo, "graphes": graphes,
        "echecs": sorted(echecs),
        "incidents": base.lire(
            "SELECT titre, gravite, debut, fin FROM alertes WHERE plateforme=? AND gravite<>'info' AND debut<=? AND COALESCE(fin, ?)>=? "
            "ORDER BY debut", pid, fin, fin, debut),
        "deploiements": base.lire(
            "SELECT titre, debut ts FROM alertes WHERE cle=? AND debut BETWEEN ? AND ? ORDER BY debut", f"version:{pid}", debut, fin),
    }


def comparer(base, compte, debut, fin):
    """Temps de réponse de tous les sites sur un même graphique."""
    sources = {}
    for p in plateformes.lister(base, compte):
        nom = p["nom"] if p["nom"] not in sources else f"{p['nom']} ({p['id']})"
        sources[nom] = ("SELECT ts, CASE WHEN ok THEN ms END v FROM mesures WHERE cible=? AND ts BETWEEN ? AND ?", (f"{p['id']}:site", debut, fin))
    return {
        "debut": debut, "fin": fin, "disponibilite": {}, "echecs": [], "deploiements": [],
        "graphes": [_graphe(base, "comparaison", "Vitesse de réponse des sites", "ms", choisir_pas(fin - debut), sources)],
        "incidents": base.lire(
            "SELECT titre, gravite, debut, fin FROM alertes WHERE gravite IN ('haute','critique') AND debut<=? AND COALESCE(fin, ?)>=? "
            "AND plateforme IN (SELECT id FROM plateformes WHERE proprietaire=?) ORDER BY debut", fin, fin, debut, compte),
    }
