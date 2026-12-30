import asyncio
import hashlib
import hmac
import logging
import time
from collections import deque
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import alertes, config, courbes, plateformes, railway, securite, sondes, stats
from .base import Base

logging.getLogger("httpx").setLevel(logging.WARNING)  # une ligne par contrôle noierait les vrais messages
MOT_DE_PASSE = config.env("MOT_DE_PASSE")
if len(MOT_DE_PASSE) < 12:
    raise SystemExit("MOT_DE_PASSE absent ou trop court : 12 caractères minimum (voir .env.example).")

config.DONNEES.mkdir(parents=True, exist_ok=True)
base = Base(config.DONNEES / "monitor.db")
plateformes.amorcer(base)
memoire = railway.Memoire()
simultanees = asyncio.Semaphore(20)
marche = {"cycle": time.time(), "internet": True}
essais = deque(maxlen=20)
_cache = {}


# ---------- Surveillance ----------

def enregistrer(ts, cible, r):
    base.ecrire("INSERT INTO mesures VALUES(?,?,?,?,?,?)", ts, cible, r["ok"], r["code"], r["ms"], r["detail"])


async def cycle_sondes():
    async def controler(reglages):
        async with simultanees:
            return await sondes.controler_avec_reprise(reglages["url"], reglages["attendu"])

    cibles = list(plateformes.cibles(base))
    res = await asyncio.gather(*(controler(r) for _, _, _, r in cibles))
    # Tout est en échec : est-ce les plateformes, ou notre propre connexion ?
    marche["internet"] = any(r["ok"] for r in res) or await sondes.internet_ok()
    if marche["internet"]:
        ts = int(time.time())
        for (cible, *_), r in zip(cibles, res, strict=True):
            enregistrer(ts, cible, r)


async def hygiene(p):
    for genre in ("site", "api"):
        if p[genre]:
            base.poser(f"certificat:{p['id']}:{genre}", await sondes.jours_certificat(p[genre]["url"]))
    base.poser(f"controles:{p['id']}", securite.completer(await securite.auditer(p), base.etat(f"controles:{p['id']}")))
    age = base.un("SELECT ts FROM etats WHERE cle=?", f"domaine:{p['id']}") or 0
    if time.time() - age > 86000:
        jours = await sondes.jours_domaine(urlsplit(p["site"]["url"]).hostname)
        if jours is not None:
            base.poser(f"domaine:{p['id']}", jours)


async def cycle_hygiene():
    for p in plateformes.lister(base):
        await hygiene(p)
    base.purger()


async def cycle_railway():
    for p in plateformes.lister(base):
        if p["jeton"]:
            await relever_railway(p)


async def relever_railway(p):
    pid = p["id"]
    try:
        jeton = plateformes.jeton(base, pid)
        ancien = {s["nom"]: s["deploiement"] for s in base.etat(f"railway:{pid}", {"services": []})["services"]}
        nouveau = await railway.collecter(base, memoire, p, jeton)
        base.poser(f"railway:{pid}", nouveau)
        base.poser(f"source:{pid}", {"echecs": 0, "erreur": ""})
        for s in nouveau["services"]:
            if ancien.get(s["nom"]) and s["deploiement"] and s["deploiement"] != ancien[s["nom"]]:
                t = int(time.time())
                base.ecrire("INSERT INTO alertes(cle,plateforme,gravite,titre,detail,action,debut,fin) VALUES(?,?,?,?,?,?,?,?)",
                            f"version:{pid}", pid, "info", f"{p['nom']} : nouveau déploiement ({s['nom']})", "", "", t, t)
    except Exception as e:  # une source en panne ne doit jamais arrêter la surveillance
        source = base.etat(f"source:{pid}", {"echecs": 0})
        detail = str(e) if isinstance(e, railway.ErreurRailway) else f"réponse inattendue ({type(e).__name__})"
        base.poser(f"source:{pid}", {"echecs": source["echecs"] + 1, "erreur": detail})


async def cycle_stats():
    for p in plateformes.lister(base):
        if p["stats"]:
            await relever_stats(p)


async def relever_stats(p):
    pid = p["id"]
    try:
        stats.enregistrer(base, pid, await stats.lire(p["stats"], plateformes.cle_stats(base, pid)))
        base.poser(f"source_stats:{pid}", {"echecs": 0, "erreur": ""})
    except stats.ErreurStats as e:
        base.poser(f"source_stats:{pid}", {"echecs": base.etat(f"source_stats:{pid}", {"echecs": 0})["echecs"] + 1, "erreur": str(e)})


async def cycle_alertes():
    if marche["internet"]:
        alertes.appliquer(base, list(alertes.evaluer(base, memoire)))
        await alertes.notifier(base)


async def signe_de_vie():
    url = config.env("SIGNE_DE_VIE_URL")
    if url:
        async with httpx.AsyncClient(timeout=10) as c:
            await c.get(url)


async def boucle(periode, *taches):
    while True:
        debut = time.monotonic()
        for tache in taches:
            try:
                await tache()
            except Exception as e:
                print(f"[boucle] {tache.__name__} : {type(e).__name__}", flush=True)
                if tache is not signe_de_vie:
                    break  # pas de signe de vie si le travail n'a pas été fait
        else:
            if cycle_sondes in taches:
                marche["cycle"] = time.time()
        await asyncio.sleep(max(1, periode - (time.monotonic() - debut)))


@asynccontextmanager
async def vie(_):
    taches = [asyncio.create_task(boucle(60, cycle_sondes, cycle_alertes, signe_de_vie)),
              asyncio.create_task(boucle(3600, cycle_hygiene)),
              asyncio.create_task(boucle(railway.PERIODE, cycle_railway)),
              asyncio.create_task(boucle(railway.PERIODE, cycle_stats))]
    yield
    for t in taches:
        t.cancel()


app = FastAPI(lifespan=vie, docs_url=None, redoc_url=None, openapi_url=None)


# ---------- Accès ----------

CLE = hashlib.scrypt(MOT_DE_PASSE.encode(), salt=b"zsr-monitor-session", n=2**14, r=8, p=1)
DUREE_SESSION = 30 * 86400


def signer(expire):
    return f"{expire}.{hmac.new(CLE, str(expire).encode(), hashlib.sha256).hexdigest()}"


def connecte(request: Request):
    expire, _, _ = request.cookies.get("session", "").partition(".")
    if not (expire.isascii() and expire.isdigit() and int(expire) > time.time()
            and hmac.compare_digest(signer(int(expire)), request.cookies["session"])):
        raise HTTPException(401)


@app.middleware("http")
async def entetes(request, suivant):
    r = await suivant(request)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Cache-Control"] = "no-store"
    return r


@app.get("/sante")
def sante():
    ok = time.time() - marche["cycle"] < 300
    return JSONResponse({"statut": "ok" if ok else "bloqué"}, 200 if ok else 503)


@app.post("/api/connexion")
async def connexion(request: Request):
    recents = [t for t in essais if time.time() - t < 60]
    if len(recents) >= 10:
        raise HTTPException(429, "Trop d'essais. Patientez une minute.")
    try:
        saisi = str((await request.json())["mot_de_passe"])
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400) from None
    if not hmac.compare_digest(saisi.encode(), MOT_DE_PASSE.encode()):
        essais.append(time.time())
        raise HTTPException(403, "Mot de passe incorrect.")
    r = JSONResponse({"ok": True})
    r.set_cookie("session", signer(int(time.time()) + DUREE_SESSION), max_age=DUREE_SESSION,
                 httponly=True, samesite="strict", secure=config.SUR_RAILWAY)
    return r


@app.post("/api/deconnexion")
def deconnexion():
    r = JSONResponse({"ok": True})
    r.delete_cookie("session")
    return r


# ---------- Données du tableau de bord ----------

def dispo(cible, jours):
    cle, t = (cible, jours), time.time()
    if cle not in _cache or t - _cache[cle][0] > 55:
        r = base.lire("SELECT COUNT(*) n, SUM(ok) ok, MIN(ts) depuis FROM mesures WHERE cible=? AND ts>?", cible, int(t - jours * 86400))[0]
        _cache[cle] = (t, {"pct": 100 * r["ok"] / r["n"] if r["n"] else None, "depuis": r["depuis"]})
    return _cache[cle][1]


def tendance(cible, heures=24, points=144):
    t = int(time.time())
    pas = max(60, heures * 3600 // points)
    return base.lire("SELECT ts/?*? ts, CAST(AVG(CASE WHEN ok THEN ms END) AS INTEGER) ms, SUM(1-ok) echecs "
                     "FROM mesures WHERE cible=? AND ts>? GROUP BY ts/? ORDER BY ts", pas, pas, cible, t - heures * 3600, pas)


def barre(cible, tranches, pas):
    """Disponibilité par tranche, de la plus ancienne à la plus récente. None : pas de mesure."""
    cle, t = (cible, "barre", pas), time.time()
    if cle not in _cache or t - _cache[cle][0] > 55:
        fin = int(t) // pas
        r = {x["b"]: x for x in base.lire("SELECT ts/? b, COUNT(*) n, SUM(ok) ok FROM mesures WHERE cible=? AND ts>=? GROUP BY b",
                                          pas, cible, (fin - tranches + 1) * pas)}
        _cache[cle] = (t, [{"ts": b * pas, "pct": 100 * r[b]["ok"] / r[b]["n"] if b in r else None} for b in range(fin - tranches + 1, fin + 1)])
    return _cache[cle][1]


@app.get("/api/etat", dependencies=[Depends(connecte)])
def etat():
    t = int(time.time())
    jour = time.strftime("%Y-%m-%d")
    fiches = []
    for p in plateformes.lister(base):
        pid = p["id"]
        certificats = [j for g in ("site", "api") if (j := base.etat(f"certificat:{pid}:{g}")) is not None]
        jeton = p["jeton"]
        releve_ok = jeton and base.etat(f"source:{pid}", {"echecs": 1})["echecs"] == 0  # sinon : inconnu, pas « aucune attaque »
        fiches.append({
            "id": pid, "nom": p["nom"], "url": p["site"]["url"], "reglages": {"site": p["site"], "api": p["api"], "stats": p["stats"]},
            "cibles": [{"type": g, "url": r["url"], "h24": dispo(c, 1), "j30": dispo(c, 30), "barre": barre(c, 24, 3600),
                        "dernier": (base.lire("SELECT ts,ok,code,ms,detail FROM mesures WHERE cible=? ORDER BY ts DESC LIMIT 1", c) or [None])[0]}
                       for c, q, g, r in plateformes.cibles(base) if q["id"] == pid],
            "courbe": tendance(f"{pid}:site"),
            "certificat": min(certificats) if certificats else None, "domaine": base.etat(f"domaine:{pid}"),
            "securite": securite.bilan(base, p), "stats": base.etat(f"stats:{pid}"), "source_stats": base.etat(f"source_stats:{pid}"),
            "attaques": sum(e[1] != "requete" for e in memoire.recents(pid)) if releve_ok else None,
            "requetes": base.un("SELECT SUM(valeur) FROM series WHERE plateforme=? AND nom LIKE '_xx' AND ts>?", pid, t - 86400) if jeton else None,
            "railway": jeton, "source": base.etat(f"source:{pid}"),
            "visiteurs": base.un("SELECT COUNT(*) FROM visites WHERE plateforme=? AND jour=?", pid, jour) if jeton else None,
        })
    return {
        "maintenant": t, "dernier_cycle": int(marche["cycle"]), "internet": marche["internet"], "plateformes": fiches,
        "alertes": base.lire("SELECT * FROM alertes WHERE fin IS NULL ORDER BY debut DESC"),
        "journal": base.lire("SELECT * FROM alertes WHERE fin IS NOT NULL AND debut>? ORDER BY debut DESC LIMIT 50", t - 30 * 86400),
        "seuils": config.SEUILS,
        "branchements": {"email": alertes.email_configure(), "envoi": base.etat("envoi", ""), "signe_de_vie": bool(config.env("SIGNE_DE_VIE_URL")),
                         "stockage": bool(config.VOLUME) or not config.SUR_RAILWAY},
    }


@app.get("/api/plateformes/{pid}", dependencies=[Depends(connecte)])
def detail(pid: str, heures: int = 24):
    if not plateformes.trouver(base, pid):
        raise HTTPException(404)
    heures = min(max(heures, 1), 24 * config.RETENTION_JOURS)
    t = int(time.time())
    jour = time.strftime("%Y-%m-%d", time.localtime(t - heures * 3600))
    ev = memoire.recents(pid)
    suspects = {}
    for _, genre, ip, chemin, _ in ev:
        if genre != "requete":
            s = suspects.setdefault((ip, genre), {"ip": ip, "genre": genre, "n": 0, "exemple": chemin})
            s["n"] += 1
    return {
        "jours": {g: barre(c, 30, 86400) for c, p, g, _ in plateformes.cibles(base) if p["id"] == pid},
        "services": base.etat(f"railway:{pid}", {"services": [], "tronque": False}),
        "codes": {r["nom"]: r["n"] for r in base.lire(
            "SELECT nom, SUM(valeur) n FROM series WHERE plateforme=? AND nom LIKE '_xx' AND ts>? GROUP BY nom", pid, t - heures * 3600)},
        "p95": base.un("SELECT valeur FROM series WHERE plateforme=? AND nom='p95' ORDER BY ts DESC LIMIT 1", pid),
        "visiteurs": base.lire("SELECT jour, COUNT(*) n FROM visites WHERE plateforme=? AND jour>=? GROUP BY jour ORDER BY jour", pid, jour),
        "pages": base.lire("SELECT chemin, SUM(n) n FROM pages WHERE plateforme=? AND jour>=? GROUP BY chemin ORDER BY n DESC LIMIT 8", pid, jour),
        "attaques": base.lire(
            "SELECT date(ts, 'unixepoch', 'localtime') jour, CAST(SUM(valeur) AS INTEGER) n FROM series "
            "WHERE plateforme=? AND nom IN ('attaque_scan','attaque_connexion') AND service='' AND ts>? GROUP BY jour", pid, t - heures * 3600),
        "suspects": sorted(suspects.values(), key=lambda s: -s["n"])[:10],
    }


def periode(debut, fin):
    t = int(time.time())
    fin = min(fin, t)
    debut = max(debut, t - config.RETENTION_JOURS * 86400)
    if fin - debut < 300:
        raise HTTPException(422, "Choisissez une période d'au moins 5 minutes, dans les 90 derniers jours.")
    return debut, fin


@app.get("/api/plateformes/{pid}/courbes", dependencies=[Depends(connecte)])
def lire_courbes(pid: str, debut: int, fin: int):
    p = plateformes.trouver(base, pid)
    if not p:
        raise HTTPException(404)
    return courbes.construire(base, p, *periode(debut, fin))


@app.get("/api/comparaison", dependencies=[Depends(connecte)])
def comparaison(debut: int, fin: int):
    return courbes.comparer(base, *periode(debut, fin))


# ---------- Gestion des sites ----------

class Fiche(BaseModel):
    nom: str = Field(min_length=1, max_length=60)
    site: str = Field(min_length=1, max_length=300)
    attendu_site: str = Field("", max_length=200)
    api: str = Field("", max_length=300)
    attendu_api: str = Field("", max_length=200)
    jeton: str = Field("", max_length=200)      # vide : garder l'actuel
    retirer_jeton: bool = False
    stats: str = Field("", max_length=300)      # adresse du connecteur ; vide : débrancher
    cle_stats: str = Field("", max_length=200)  # vide : garder l'actuelle
    forcer: bool = False                        # enregistrer même si le site ne répond pas


async def valider(fiche, pid=None):
    """Vérifie adresses et jeton avant d'enregistrer. Rend les premières mesures."""
    fiche.nom = fiche.nom.strip()
    if not fiche.nom:
        raise HTTPException(422, "Donnez un nom au site.")
    mesures = {}
    for genre, libelle in (("site", "Le site"), ("api", "L'API")):
        url = getattr(fiche, genre).strip()
        if not url:
            continue
        try:
            url = await plateformes.normaliser(url)
        except ValueError as e:
            raise HTTPException(422, f"{libelle} : {e}") from None
        setattr(fiche, genre, url)
        mesures[genre] = r = await sondes.controler(url, getattr(fiche, f"attendu_{genre}"))
        if not r["ok"] and not fiche.forcer:
            raise HTTPException(409, f"{libelle} ne passe pas le contrôle : {r['detail']}.")
    if not fiche.site:
        raise HTTPException(422, "Indiquez l'adresse du site.")
    if fiche.jeton.strip():
        try:
            await railway.verifier_jeton(fiche.jeton.strip())
        except railway.ErreurRailway as e:
            raise HTTPException(422, f"Jeton Railway refusé : {e}") from None
    fiche.stats = fiche.stats.strip()
    if fiche.stats:
        ancien = (plateformes.trouver(base, pid) or {}).get("stats") if pid else ""
        try:
            fiche.stats = await plateformes.normaliser(fiche.stats)
            if not fiche.cle_stats.strip() and fiche.stats != ancien:  # ne jamais envoyer une clé enregistrée à une nouvelle adresse
                raise HTTPException(422, "Utilisateurs : saisissez la clé (MONITOR_CLE) qui va avec cette adresse.")
            if fiche.cle_stats.strip():
                await stats.lire(fiche.stats, fiche.cle_stats.strip())
        except (ValueError, stats.ErreurStats) as e:
            raise HTTPException(422, f"Utilisateurs : {e}") from None
    return mesures


def demarrer(pid, mesures, taches):
    """Première mesure et contrôles tout de suite, sans attendre le prochain cycle."""
    p = plateformes.trouver(base, pid)
    for genre, r in mesures.items():
        enregistrer(int(time.time()), f"{pid}:{genre}", r)
    _cache.clear()
    taches.add_task(hygiene, p)
    if p["jeton"]:
        taches.add_task(relever_railway, p)
    if p["stats"]:
        taches.add_task(relever_stats, p)
    return {"id": pid}


@app.post("/api/plateformes", dependencies=[Depends(connecte)], status_code=201)
async def ajouter(fiche: Fiche, taches: BackgroundTasks):
    mesures = await valider(fiche)
    return demarrer(plateformes.creer(base, fiche), mesures, taches)


@app.put("/api/plateformes/{pid}", dependencies=[Depends(connecte)])
async def modifier(pid: str, fiche: Fiche, taches: BackgroundTasks):
    if not plateformes.trouver(base, pid):
        raise HTTPException(404)
    mesures = await valider(fiche, pid)
    plateformes.modifier(base, pid, fiche)
    return demarrer(pid, mesures, taches)


@app.delete("/api/plateformes/{pid}", dependencies=[Depends(connecte)])
def supprimer(pid: str):
    if not plateformes.trouver(base, pid):
        raise HTTPException(404)
    plateformes.supprimer(base, pid)
    memoire.evenements.pop(pid, None)
    return {"ok": True}


@app.post("/api/alertes/{aid}/acquitter", dependencies=[Depends(connecte)])
def acquitter(aid: int):
    base.ecrire("UPDATE alertes SET acquittee=1 WHERE id=?", aid)
    return {"ok": True}


@app.post("/api/test-alerte", dependencies=[Depends(connecte)])
async def test_alerte():
    if not alertes.email_configure():
        raise HTTPException(409, "E-mail non configuré : renseignez BREVO_API_KEY, ALERTE_EMAIL_DE et ALERTE_EMAIL_A.")
    erreur = await alertes.envoyer("[TEST] Monitor", "🔔 Ceci est un test : les alertes de Monitor arrivent bien.")
    base.poser("envoi", erreur)
    if erreur:
        raise HTTPException(502, erreur)
    return {"ok": True}
