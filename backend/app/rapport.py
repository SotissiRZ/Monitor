"""Chiffres du rapport remis au client : ce qui a été mesuré, sur la période réellement couverte."""
import statistics
import time

JOURS = 30


def construire(base, p, maintenant=None):
    maintenant = maintenant or int(time.time())
    pid, limite = p["id"], maintenant - JOURS * 86400
    mesures = base.lire("SELECT ts, ok, ms FROM mesures WHERE cible=? AND ts>? ORDER BY ts", f"{pid}:site", limite)
    debut = mesures[0]["ts"] if mesures else None
    vitesses = [m["ms"] for m in mesures if m["ok"]]
    pannes = base.lire("SELECT titre, detail, debut, fin FROM alertes WHERE plateforme=? AND cle LIKE 'panne:%' AND COALESCE(fin, ?)>? ORDER BY debut",
                       pid, maintenant, limite)
    signales = base.lire("SELECT fin FROM alertes WHERE plateforme=? AND gravite<>'info' AND COALESCE(fin, ?)>?", pid, maintenant, limite)
    return {
        "debut": debut, "fin": maintenant,
        "en_ligne": 100 * sum(m["ok"] for m in mesures) / len(mesures) if mesures else None,
        "verifications": len(mesures), "vitesse": statistics.median(vitesses) if vitesses else None,
        "pannes": pannes, "signales": len(signales), "regles": sum(a["fin"] is not None for a in signales),
        "attaques": int(base.un("SELECT SUM(valeur) FROM series WHERE plateforme=? AND nom IN ('attaque_scan','attaque_connexion') "
                                "AND service='' AND ts>?", pid, limite) or 0) if p["jeton"] else None,
    }
