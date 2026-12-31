import asyncio
import json
import logging
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, contextmanager
from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from . import alertes, analyse, cloudflare, comptes, config, courbes, flux, plateformes, railway, rapport, securite, sondes, stats, suivis, visites
from .base import Base

logging.getLogger("httpx").setLevel(logging.WARNING)  # une ligne par contrôle noierait les vrais messages
MOT_DE_PASSE = config.env("MOT_DE_PASSE")
if len(MOT_DE_PASSE) < 12:
    raise SystemExit("MOT_DE_PASSE absent ou trop court : 12 caractères minimum (voir .env.example).")

config.DONNEES.mkdir(parents=True, exist_ok=True)
base = Base(config.DONNEES / "monitor.db")
plateformes.amorcer(base)
comptes.amorcer(base)
memoire = railway.Memoire()
simultanees = asyncio.Semaphore(50)
marche = {"cycle": time.time(), "internet": True}
_cache = {}
_en_cours = set()
_taches = set()  # garde une référence : sans elle, Python peut abandonner une tâche en route


@contextmanager
def seul(travail):
    """Faux si ce travail tourne déjà : deux vérifications en même temps feraient bloquer Monitor par l'hébergeur."""
    if travail in _en_cours:
        yield False
        return
    _en_cours.add(travail)
    try:
        yield True
    finally:
        _en_cours.discard(travail)


# ---------- Surveillance ----------

def enregistrer(ts, cible, r):
    base.ecrire("INSERT INTO mesures VALUES(?,?,?,?,?,?)", ts, cible, r["ok"], r["code"], r["ms"], r["detail"])


async def cycle_sondes():
    async def controler(reglages):
        async with simultanees:
            return await sondes.controler_avec_reprise(reglages["url"], reglages["attendu"])

    cibles = list(plateformes.cibles(base))
    cibles += [(suivis.cible(x), None, "page", x) for x in suivis.pages(base)]
    res = await asyncio.gather(*(controler(r) for _, _, _, r in cibles))
    # Tout est en échec : est-ce les plateformes, ou notre propre connexion ?
    marche["internet"] = any(r["ok"] for r in res) or await sondes.internet_ok()
    if marche["internet"]:
        ts = int(time.time())
        for (cible, *_), r in zip(cibles, res, strict=True):
            enregistrer(ts, cible, r)


async def hygiene(p):
    with seul(f"audit:{p['id']}") as libre:
        if libre:
            await _hygiene(p)


async def _hygiene(p):
    for genre in ("site", "api"):
        if p[genre]:
            base.poser(f"certificat:{p['id']}:{genre}", await sondes.jours_certificat(p[genre]["url"]))
    evites = set(base.etat(f"evites:{p['id']}", []))  # hébergeurs qui bloquent Monitor dès qu'il cherche des failles
    controles = await securite.auditer(p, evites)
    base.poser(f"evites:{p['id']}", sorted(evites))
    base.poser(f"controles:{p['id']}", securite.completer(controles, base.etat(f"controles:{p['id']}")))
    age = base.un("SELECT ts FROM etats WHERE cle=?", f"domaine:{p['id']}") or 0
    if time.time() - age > 86000:
        jours = await sondes.jours_domaine(urlsplit(p["site"]["url"]).hostname)
        if jours is not None:
            base.poser(f"domaine:{p['id']}", jours)


async def cycle_hygiene():
    """Contrôle les sites qui ne l'ont pas été depuis 6 h. Un redémarrage ne relance donc pas tout."""
    ensemble = asyncio.Semaphore(4)

    async def un(p):
        async with ensemble:
            try:
                await hygiene(p)
            except Exception as e:  # le site d'une personne ne doit pas bloquer ceux des autres
                print(f"[audit] {p['id']} : {type(e).__name__}", flush=True)
    limite = time.time() - 6 * 3600
    await asyncio.gather(*(un(p) for p in plateformes.lister(base)
                           if (base.un("SELECT ts FROM etats WHERE cle=?", f"controles:{p['id']}") or 0) < limite))
    base.purger()


async def cycle_railway():
    for p in plateformes.lister(base):
        if p["jeton"]:
            await relever_railway(p)


async def relever_railway(p):
    with seul(f"railway:{p['id']}") as libre:
        if libre:
            await _relever_railway(p)


async def _relever_railway(p):
    pid = p["id"]
    try:
        jeton = plateformes.jeton(base, pid)
        ancien = {s["nom"]: s["deploiement"] for s in base.etat(f"railway:{pid}", {"services": []})["services"]}
        nouveau = await railway.collecter(base, memoire, p, jeton)
        base.poser(f"railway:{pid}", nouveau)
        base.poser(f"source:{pid}", {"echecs": 0, "erreur": ""})
        await relever_reseau(pid, jeton)
        for s in nouveau["services"]:
            if ancien.get(s["nom"]) and s["deploiement"] and s["deploiement"] != ancien[s["nom"]]:
                t = int(time.time())
                base.ecrire("INSERT INTO alertes(cle,plateforme,gravite,titre,detail,action,debut,fin) VALUES(?,?,?,?,?,?,?,?)",
                            f"version:{pid}", pid, "info", f"{p['nom']} : nouvelle version en ligne ({s['nom']})", "", "", t, t)
    except Exception as e:  # une source en panne ne doit jamais arrêter la surveillance
        source = base.etat(f"source:{pid}", {"echecs": 0})
        detail = str(e) if isinstance(e, railway.ErreurRailway) else f"réponse inattendue ({type(e).__name__})"
        base.poser(f"source:{pid}", {"echecs": source["echecs"] + 1, "erreur": detail})


async def relever_reseau(pid, jeton):
    try:
        await flux.relever(base, pid, jeton)
    except Exception as e:  # complément : son échec ne doit pas faire croire que le reste ne marche plus
        logging.warning("réseau %s : %s", pid, e if isinstance(e, railway.ErreurRailway) else type(e).__name__)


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


async def cycle_cloudflare():
    for p in plateformes.lister(base):
        if p["cf"]:
            await relever_cloudflare(p)


async def relever_cloudflare(p):
    pid = p["id"]
    try:
        cle = plateformes.cle_cf(base, pid)
        async with cloudflare.client_api() as c:
            avant = base.etat(f"cloudflare:{pid}") or {}
            zone = avant.get("zone") or await cloudflare.trouver_zone(c, cle, p["site"]["url"])
            if not zone:
                raise cloudflare.ErreurCloudflare("Cette clé ne donne plus accès à votre nom de domaine.")
            passage = await cloudflare.passage(p["site"]["url"], avant)
            releve = {**await cloudflare.relever(c, cle, zone, passage["depuis"]), **passage}
        if (plateformes.trouver(base, pid) or {}).get("cf"):  # débranché pendant la lecture ?
            base.poser(f"cloudflare:{pid}", releve)
            base.poser(f"source_cf:{pid}", {"erreur": ""})
    except cloudflare.ErreurCloudflare as e:
        base.poser(f"source_cf:{pid}", {"erreur": str(e)})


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
              asyncio.create_task(boucle(900, cycle_hygiene)),
              asyncio.create_task(boucle(railway.PERIODE, cycle_railway)),
              asyncio.create_task(boucle(railway.PERIODE, cycle_stats)),
              asyncio.create_task(boucle(900, cycle_cloudflare))]
    yield
    for t in taches:
        t.cancel()


app = FastAPI(lifespan=vie, docs_url=None, redoc_url=None, openapi_url=None)


# ---------- Accès ----------

def connecte(request: Request):
    compte = comptes.lire_session(base, request.cookies.get("session", ""))
    if not compte:
        raise HTTPException(401)
    return compte


Compte = Annotated[dict, Depends(connecte)]


def mien(pid, compte):
    """Le site demandé, s'il appartient à ce compte. Sinon 404 : ne pas révéler qu'il existe."""
    p = plateformes.trouver(base, pid)
    if not p or p["proprietaire"] != compte["id"]:
        raise HTTPException(404, "Ce site n'existe pas.")
    return p


def limiter(cle, maximum, secondes, message="Trop d'essais. Patientez quelques minutes."):
    if comptes.trop(cle, maximum, secondes):
        raise HTTPException(429, message)


def ip(request):
    # Railway écrit X-Real-IP lui-même. Ailleurs, n'importe quel visiteur pourrait l'inventer.
    return (config.SUR_RAILWAY and request.headers.get("x-real-ip")) or request.client.host


@app.middleware("http")
async def entetes(request, suivant):
    r = await suivant(request)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers.setdefault("Cache-Control", "no-store")
    return r


@app.get("/sante")
def sante():
    ok = time.time() - marche["cycle"] < 300
    return JSONResponse({"statut": "ok" if ok else "bloqué"}, 200 if ok else 503)


class Identifiants(BaseModel):
    email: str = Field(max_length=200)
    mot_de_passe: str = Field(max_length=200)


class Email(BaseModel):
    email: str = Field(max_length=200)


class Inscription(Identifiants):
    prenom: str = Field(max_length=100)
    nom: str = Field(max_length=100)


class Lien(BaseModel):
    jeton: str = Field(max_length=100)


class NouveauMotDePasse(Lien):
    prenom: str = Field("", max_length=100)  # demandés seulement pour un nouveau compte
    nom: str = Field("", max_length=100)
    mot_de_passe: str = Field(max_length=200)


class ChangementMotDePasse(BaseModel):
    actuel: str = Field(max_length=200)
    nouveau: str = Field(max_length=200)


class Reglages(BaseModel):
    alertes: bool | None = None
    prenom: str | None = Field(None, max_length=100)
    nom: str | None = Field(None, max_length=100)
    entreprise: str | None = Field(None, max_length=100)  # en tête des rapports remis aux clients
    contact: str | None = Field(None, max_length=100)


class Confirmation(BaseModel):
    mot_de_passe: str = Field(max_length=200)


def propre(f, *args):
    try:
        return f(*args)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


def session(compte, statut=200):
    r = JSONResponse({"ok": True}, statut)
    r.set_cookie("session", comptes.ouvrir(base, compte), max_age=comptes.SESSION, httponly=True, samesite="strict", secure=config.SUR_RAILWAY)
    return r


def inscription():
    """Par lien reçu par e-mail. Sans e-mail configuré, création directe sur un PC seulement : l'adresse n'est pas prouvée."""
    return "email" if alertes.email_configure() else "fermee" if config.SUR_RAILWAY else "directe"


@app.get("/api/acces")
def acces():
    return {"inscription": inscription()}


@app.post("/api/connexion")
def connexion(saisie: Identifiants, request: Request):
    email = saisie.email.strip().lower()
    limiter(f"connexion:{ip(request)}", 30, 900)
    limiter(f"connexion:{ip(request)}:{email}", 8, 900)
    compte = comptes.identifier(base, email, saisie.mot_de_passe)
    if not compte:
        raise HTTPException(403, "Adresse e-mail ou mot de passe incorrect.")
    return session(compte)


@app.post("/api/deconnexion")
def deconnexion(request: Request):
    comptes.fermer(base, request.cookies.get("session", ""))
    r = JSONResponse({"ok": True})
    r.delete_cookie("session")
    return r


@app.post("/api/comptes", status_code=201)
def creer_compte(saisie: Inscription, request: Request):
    if inscription() != "directe":
        raise HTTPException(409, "Demandez un lien par e-mail pour créer votre compte.")
    limiter(f"inscription:{ip(request)}", 10, 3600)
    prenom, nom = propre(comptes.identite, saisie.prenom, saisie.nom)
    email = propre(comptes.adresse, saisie.email)
    propre(comptes.mot_de_passe, saisie.mot_de_passe, email)
    if comptes.par_email(base, email):
        raise HTTPException(409, "Un compte existe déjà avec cette adresse. Connectez-vous.")
    try:
        return session(comptes.creer(base, email, saisie.mot_de_passe, False, prenom=prenom, nom=nom), 201)
    except sqlite3.IntegrityError:  # deux clics au même instant
        raise HTTPException(409, "Un compte existe déjà avec cette adresse. Connectez-vous.") from None


async def envoyer_lien(email):
    lien = f"{config.ADRESSE_PUBLIQUE}/#/lien/{comptes.creer_lien(base, email)}"
    existe = comptes.par_email(base, email)
    await alertes.envoyer(
        "Choisissez un nouveau mot de passe" if existe else "Bienvenue sur Monitor : terminez votre inscription",
        f"Bonjour,\n\n{'Pour choisir un nouveau mot de passe' if existe else 'Pour créer votre compte Monitor'}, ouvrez ce lien :\n{lien}\n\n"
        "Il est valable 2 heures et ne sert qu'une fois. Si vous n'avez rien demandé, ignorez ce message.", email)


@app.post("/api/comptes/lien")
def demander_lien(saisie: Email, request: Request, taches: BackgroundTasks):
    """Même réponse que l'adresse soit connue ou non : on ne révèle pas qui a un compte."""
    if inscription() != "email":
        raise HTTPException(409, "L'envoi d'e-mails n'est pas encore activé sur ce service.")
    email = propre(comptes.adresse, saisie.email)
    limiter(f"lien:{ip(request)}", 10, 3600)
    limiter(f"lien:{email}", 3, 3600, "Un lien vient déjà d'être envoyé. Regardez aussi dans les indésirables.")
    taches.add_task(envoyer_lien, email)
    return {"ok": True}


@app.post("/api/comptes/lien/verifier")
def verifier_lien(saisie: Lien, request: Request):
    limiter(f"jeton:{ip(request)}", 20, 900)
    email = comptes.lire_lien(base, saisie.jeton)
    if not email:
        raise HTTPException(410, "Ce lien n'est plus valable. Demandez-en un nouveau.")
    return {"email": email, "nouveau": not comptes.par_email(base, email)}


@app.post("/api/comptes/mot-de-passe")
def choisir_mot_de_passe(saisie: NouveauMotDePasse, request: Request):
    limiter(f"jeton:{ip(request)}", 20, 900)
    email, prenom, nom = comptes.lire_lien(base, saisie.jeton), "", ""
    if email:
        if not comptes.par_email(base, email):
            prenom, nom = propre(comptes.identite, saisie.prenom, saisie.nom)
        propre(comptes.mot_de_passe, saisie.mot_de_passe, email)
    compte = email and comptes.utiliser_lien(base, saisie.jeton, saisie.mot_de_passe, prenom, nom)
    if not compte:
        raise HTTPException(410, "Ce lien n'est plus valable. Demandez-en un nouveau.")
    return session(compte)


def reconfirmer(compte, mdp):
    limiter(f"confirmer:{compte['id']}", 8, 900)
    if not comptes.identifier(base, compte["email"], mdp):
        raise HTTPException(403, "Mot de passe actuel incorrect.")


@app.put("/api/compte")
def regler_compte(saisie: Reglages, compte: Compte):
    if saisie.prenom is not None or saisie.nom is not None:
        prenom, nom = propre(comptes.identite, saisie.prenom or "", saisie.nom or "")
        base.ecrire("UPDATE comptes SET prenom=?, nom=? WHERE id=?", prenom, nom, compte["id"])
    for colonne in ("entreprise", "contact"):
        if (v := getattr(saisie, colonne)) is not None:
            base.ecrire(f"UPDATE comptes SET {colonne}=? WHERE id=?", " ".join(v.split()), compte["id"])
    if saisie.alertes is not None:
        base.ecrire("UPDATE comptes SET alertes=? WHERE id=?", saisie.alertes, compte["id"])
    return {"ok": True}


PHOTO_MAX = 200_000  # le navigateur envoie un carré de 256 px, soit 10 à 40 Ko


@app.put("/api/compte/photo")
async def changer_photo(request: Request, compte: Compte):
    """Image JPEG brute, déjà recadrée par le navigateur. Rendue à son seul propriétaire, toujours comme JPEG."""
    limiter(f"photo:{compte['id']}", 30, 900)
    image = b""
    async for morceau in request.stream():
        image += morceau
        if len(image) > PHOTO_MAX:
            raise HTTPException(413, "Cette photo est trop lourde.")
    if not image.startswith(b"\xff\xd8\xff"):
        raise HTTPException(415, "Ce fichier n'est pas une photo utilisable.")
    base.ecrire("INSERT OR REPLACE INTO photos VALUES(?,?,?)", compte["id"], secrets.token_hex(8), image)
    return {"ok": True}


@app.get("/api/compte/photo")
def lire_photo(compte: Compte):
    image = base.un("SELECT image FROM photos WHERE compte=?", compte["id"])
    if not image:
        raise HTTPException(404)
    # L'adresse contient la version : une nouvelle photo a une nouvelle adresse.
    return Response(image, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=2592000, immutable"})


@app.delete("/api/compte/photo")
def retirer_photo(compte: Compte):
    base.ecrire("DELETE FROM photos WHERE compte=?", compte["id"])
    return {"ok": True}


@app.post("/api/compte/mot-de-passe")
def changer_mot_de_passe(saisie: ChangementMotDePasse, compte: Compte):
    reconfirmer(compte, saisie.actuel)
    comptes.changer(base, compte, propre(comptes.mot_de_passe, saisie.nouveau, compte["email"]))
    return session(compte)


@app.post("/api/compte/supprimer")
def supprimer_compte(saisie: Confirmation, compte: Compte):
    reconfirmer(compte, saisie.mot_de_passe)
    if compte["admin"]:
        raise HTTPException(409, "Le compte du responsable ne peut pas être supprimé.")
    for p in plateformes.lister(base, compte["id"]):
        suivis.supprimer(base, p["id"])
        plateformes.supprimer(base, p["id"])
        memoire.evenements.pop(p["id"], None)
    comptes.supprimer(base, compte["id"])
    return {"ok": True}


# ---------- Visites envoyées par les sites ----------

@app.post("/api/visite", status_code=204)
async def visite(request: Request):
    """Appelée par le navigateur des visiteurs, sans compte. Toujours la même réponse : elle ne dit pas quels sites existent."""
    corps = b""
    async for morceau in request.stream():
        corps += morceau
        if len(corps) > 1000:
            return Response(status_code=204)
    v = visites.lire(corps)
    if v and not comptes.trop(f"visite:{ip(request)}", 120, 60):
        p = plateformes.trouver(base, v[0])
        if p and visites.du_site(p, request.headers.get("origin", "")):
            visites.noter(base, p, *v[1:], ip(request), request.headers.get("user-agent", "")[:300])
    return Response(status_code=204)


# ---------- Signaux envoyés par les tâches automatiques ----------

@app.api_route("/api/signal/{jeton}", methods=["GET", "POST"])
@app.api_route("/api/signal/{jeton}/echec", methods=["GET", "POST"])
def signal(jeton: str, request: Request):
    """Sans compte : l'adresse secrète fait foi. Même réponse si elle est inconnue."""
    if comptes.trop(f"signal:{ip(request)}", 120, 60):
        raise HTTPException(429, "Trop de signaux.")
    suivis.signaler(base, jeton, not request.url.path.endswith("/echec"))
    return {"ok": True}


# ---------- Données du tableau de bord ----------

def derniere(cible):
    return (base.lire("SELECT ts,ok,code,ms,detail FROM mesures WHERE cible=? ORDER BY ts DESC LIMIT 1", cible) or [None])[0]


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


def lire_cf(pid):
    """Relevé Cloudflare, seulement si les visites du site y passent : sinon il ne compte que le reste du domaine."""
    cf = base.etat(f"cloudflare:{pid}") or {}
    return cf if cf.get("proxy") else None


def origine_visites(p, mesure):
    """Une seule source par site, la plus juste d'abord : les additionner compterait deux fois la même personne."""
    if visites.active(base, p["id"]):
        return "code"
    # Les journaux de l'hébergeur ne comptent que ce site, sans les robots. Vides si seule l'API est hébergée là.
    if p["jeton"] and base.un("SELECT 1 FROM visites WHERE plateforme=? AND jour>=? LIMIT 1", p["id"],
                              time.strftime("%Y-%m-%d", time.localtime(time.time() - 7 * 86400))):
        return "hebergeur"
    if any(j["visiteurs"] for j in (lire_cf(p["id"]) or {}).get("jours", [])):
        return "cloudflare"
    return "hebergeur" if p["jeton"] else "code" if mesure else None


def visites_du_jour(p, origine, jour):
    if origine == "cloudflare":
        jours = cloudflare.sans_nos_controles(base, p["id"], base.etat(f"cloudflare:{p['id']}")["jours"][-1:])
        return (jours[0]["visiteurs"], jours[0]["vues"]) if jours and jours[0]["jour"] == jour else (0, 0)
    if not origine:
        return None, None
    return (base.un("SELECT COUNT(*) FROM visites WHERE plateforme=? AND jour=?", p["id"], jour),
            base.un("SELECT SUM(n) FROM pages WHERE plateforme=? AND jour=?", p["id"], jour) or 0)


A_MOI = "plateforme IN (SELECT id FROM plateformes WHERE proprietaire=?)"


def sites_max(compte):
    return 200 if compte["admin"] else comptes.SITES_MAX


@app.get("/api/etat")
def etat(compte: Compte):
    t = int(time.time())
    jour = time.strftime("%Y-%m-%d")
    fiches = []
    for p in plateformes.lister(base, compte["id"]):
        pid = p["id"]
        certificats = [j for g in ("site", "api") if (j := base.etat(f"certificat:{pid}:{g}")) is not None]
        jeton = p["jeton"]
        releve_ok = jeton and base.etat(f"source:{pid}", {"echecs": 1})["echecs"] == 0  # sinon : inconnu, pas « aucune attaque »
        mesure = (base.etat(f"mesure:{pid}") or {}).get("vu")  # dernière visite comptée par le code collé sur le site
        origine = origine_visites(p, mesure)
        visiteurs, vues = visites_du_jour(p, origine, jour)
        fiches.append({
            "id": pid, "nom": p["nom"], "url": p["site"]["url"], "reglages": {"site": p["site"], "api": p["api"], "stats": p["stats"]},
            "preuve": p["preuve"], "code_preuve": None if p["preuve"] else plateformes.code_preuve(p),
            "cibles": [{"type": g, "url": r["url"], "h24": dispo(c, 1), "j30": dispo(c, 30), "barre": barre(c, 24, 3600),
                        "dernier": derniere(c)}
                       for c, _, g, r in plateformes.adresses(p)],
            "courbe": tendance(f"{pid}:site"),
            "certificat": min(certificats) if certificats else None, "domaine": plateformes.jours_domaine(base, p),
            "verifie": base.un("SELECT ts FROM etats WHERE cle=?", f"verifie:{pid}"),
            "echeance": p["echeance"], "date_a_saisir": suivis.date_a_saisir(base, p),
            "pages": [{**x, "dernier": derniere(c), "h24": dispo(c, 1), "barre": barre(c, 24, 3600)}
                      for x in suivis.pages(base, pid) for c in [suivis.cible(x)]],
            "taches": [{**x, "etat": suivis.situation(x, t)} for x in suivis.taches(base, pid)],
            "securite": securite.bilan(base, p), "stats": base.etat(f"stats:{pid}"), "source_stats": base.etat(f"source_stats:{pid}"),
            "attaques": sum(e[1] != "requete" for e in memoire.recents(pid)) if releve_ok else None,
            "railway": jeton, "source": base.etat(f"source:{pid}"),
            "mesure": mesure, "visites": origine, "cloudflare": p["cf"], "source_cf": base.etat(f"source_cf:{pid}"),
            "proxy_cf": (base.etat(f"cloudflare:{pid}") or {}).get("proxy"),
            "visiteurs": visiteurs, "vues": vues,
        })
    return {
        "maintenant": t, "dernier_cycle": int(marche["cycle"]), "internet": marche["internet"], "plateformes": fiches,
        "alertes": base.lire(f"SELECT * FROM alertes WHERE fin IS NULL AND {A_MOI} ORDER BY debut DESC", compte["id"]),
        "journal": base.lire(f"SELECT * FROM alertes WHERE fin IS NOT NULL AND debut>? AND {A_MOI} ORDER BY debut DESC LIMIT 50",
                             t - 30 * 86400, compte["id"]),
        "adresse_publique": config.ADRESSE_PUBLIQUE if config.ADRESSE_PUBLIQUE.startswith("https://") else None,
        "seuils": config.SEUILS, "email": alertes.email_configure(), "sites_max": sites_max(compte),
        "compte": {**{c: compte[c] for c in ("email", "envoi", "prenom", "nom", "entreprise", "contact")},
                   "photo": base.un("SELECT version FROM photos WHERE compte=?", compte["id"]),
                   **{c: bool(compte[c]) for c in ("admin", "verifie", "alertes")}},
        "service": {"signe_de_vie": bool(config.env("SIGNE_DE_VIE_URL")), "adresse": config.ADRESSE_PUBLIQUE,
                    "stockage": bool(config.VOLUME) or not config.SUR_RAILWAY,
                    "comptes": base.un("SELECT COUNT(*) FROM comptes"), "sites": base.un("SELECT COUNT(*) FROM plateformes")} if compte["admin"] else None,
    }


@app.get("/api/plateformes/{pid}")
def detail(pid: str, compte: Compte, heures: int = 24):
    p = mien(pid, compte)
    heures = min(max(heures, 1), 24 * config.RETENTION_JOURS)
    t = int(time.time())
    jour = time.strftime("%Y-%m-%d", time.localtime(t - heures * 3600))
    origine = origine_visites(p, base.etat(f"mesure:{pid}"))
    releve_cf = lire_cf(pid) or {"pays": {}, "jours": []}  # pays et menaces complètent les autres sources
    cf = releve_cf if origine == "cloudflare" else None
    ev = memoire.recents(pid)
    suspects = {}
    for _, genre, ip, chemin, _ in ev:
        if genre != "requete":
            s = suspects.setdefault((ip, genre), {"ip": ip, "genre": genre, "n": 0, "exemple": chemin})
            s["n"] += 1
    return {
        "jours": {g: barre(c, 30, 86400) for c, _, g, _ in plateformes.adresses(p)},
        "services": base.etat(f"railway:{pid}", {"services": [], "tronque": False}),
        "codes": {r["nom"]: r["n"] for r in base.lire(
            "SELECT nom, SUM(valeur) n FROM series WHERE plateforme=? AND nom LIKE '_xx' AND ts>? GROUP BY nom", pid, t - heures * 3600)},
        "p95": base.un("SELECT valeur FROM series WHERE plateforme=? AND nom='p95' ORDER BY ts DESC LIMIT 1", pid),
        "pays": releve_cf["pays"],
        "menaces": [{"jour": j["jour"], "n": j["menaces"]} for j in releve_cf["jours"]],
        "visiteurs": [{"jour": j["jour"], "n": j["visiteurs"]} for j in cf["jours"]] if cf else base.lire(
            "SELECT jour, COUNT(*) n FROM visites WHERE plateforme=? AND jour>=? GROUP BY jour ORDER BY jour", pid, jour),
        "pages": [] if cf else base.lire("SELECT chemin, SUM(n) n FROM pages WHERE plateforme=? AND jour>=? GROUP BY chemin ORDER BY n DESC LIMIT 8", pid, jour),
        **{cle: [] if cf else base.lire(
            "SELECT nom, SUM(n) n FROM provenances WHERE plateforme=? AND genre=? AND jour>=? GROUP BY nom ORDER BY n DESC LIMIT 8", pid, genre, jour)
           for cle, genre in (("sources", "source"), ("appareils", "appareil"))},
        "attaques": base.lire(
            "SELECT date(ts, 'unixepoch', 'localtime') jour, CAST(SUM(valeur) AS INTEGER) n FROM series "
            "WHERE plateforme=? AND nom IN ('attaque_scan','attaque_connexion') AND service='' AND ts>? GROUP BY jour", pid, t - heures * 3600),
        "suspects": sorted(suspects.values(), key=lambda s: -s["n"])[:10],
    }


@app.get("/api/plateformes/{pid}/rapport")
def lire_rapport(pid: str, compte: Compte):
    return rapport.construire(base, mien(pid, compte))


def periode(debut, fin):
    t = int(time.time())
    fin = min(fin, t)
    debut = max(debut, t - config.RETENTION_JOURS * 86400)
    if fin - debut < 300:
        raise HTTPException(422, "Choisissez une période d'au moins 5 minutes, dans les 90 derniers jours.")
    return debut, fin


@app.get("/api/plateformes/{pid}/courbes")
def lire_courbes(pid: str, debut: int, fin: int, compte: Compte):
    return courbes.construire(base, mien(pid, compte), *periode(debut, fin))


@app.get("/api/comparaison")
def comparaison(debut: int, fin: int, compte: Compte):
    return courbes.comparer(base, compte["id"], *periode(debut, fin))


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
    autorise: bool = False                      # responsable du service : le propriétaire accepte la recherche de failles
    forcer: bool = False                        # enregistrer même si le site ne répond pas


async def valider(fiche, pid=None):
    """Vérifie adresses et jeton avant d'enregistrer. Rend les premières mesures."""
    fiche.nom = fiche.nom.strip()
    if not fiche.nom:
        raise HTTPException(422, "Donnez un nom au site.")
    mesures = {}
    for genre, libelle in (("site", "Le site"), ("api", "Le serveur")):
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
            raise HTTPException(409, f"{libelle} ne répond pas bien : {r['detail']}.")
    if not fiche.site:
        raise HTTPException(422, "Indiquez l'adresse du site.")
    if fiche.jeton.strip():
        try:
            await railway.verifier_jeton(fiche.jeton.strip())
        except railway.ErreurRailway as e:
            raise HTTPException(422, f"Railway refuse cette clé : {e}") from None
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


def limiter_sites(compte):
    limiter(f"sites:{compte['id']}", 30, 900)  # chaque enregistrement envoie des demandes vers l'extérieur


@app.post("/api/plateformes", status_code=201)
async def ajouter(fiche: Fiche, taches: BackgroundTasks, compte: Compte):
    limiter_sites(compte)
    mesures = await valider(fiche)
    # Compté après l'attente et juste avant l'écriture : deux ajouts simultanés ne dépassent pas la limite.
    if len(plateformes.lister(base, compte["id"])) >= sites_max(compte):
        raise HTTPException(403, f"Vous surveillez déjà {sites_max(compte)} sites, le maximum. Supprimez-en un pour en ajouter un autre.")
    return demarrer(plateformes.creer(base, fiche, compte), mesures, taches)


@app.put("/api/plateformes/{pid}")
async def modifier(pid: str, fiche: Fiche, taches: BackgroundTasks, compte: Compte):
    mien(pid, compte)
    limiter_sites(compte)
    mesures = await valider(fiche, pid)
    mien(pid, compte)  # supprimé entre-temps ?
    plateformes.modifier(base, pid, fiche)
    return demarrer(pid, mesures, taches)


@app.post("/api/plateformes/{pid}/preuve")
async def prouver(pid: str, taches: BackgroundTasks, compte: Compte):
    p = mien(pid, compte)
    limiter_sites(compte)
    if not await securite.prouver(p):
        raise HTTPException(409, "Le code n'a pas été trouvé. Vérifiez qu'il est bien en ligne, puis réessayez.")
    # L'adresse a pu changer pendant la recherche : la preuve ne vaut que pour celle qui a été vérifiée.
    base.ecrire("UPDATE plateformes SET preuve=1 WHERE id=? AND proprietaire=? AND site=?", pid, compte["id"], p["site"]["url"])
    taches.add_task(hygiene, mien(pid, compte))
    return {"id": pid}


async def _analyser(pid, compte, cle, lire, duree=60):
    """Lecture chez l'hébergeur, gardée un court instant en mémoire : plusieurs onglets ouverts ne la multiplient pas."""
    p, cle, t = mien(pid, compte), ("analyse", pid, *cle), time.time()
    if not p["jeton"]:
        raise HTTPException(409, "Ajoutez d'abord la clé Railway de ce site.")
    for k in [k for k, (quand, _) in _cache.items() if k[0] == "analyse" and t - quand > 60]:
        del _cache[k]
    if cle not in _cache or t - _cache[cle][0] > duree:
        limiter(f"analyse:{compte['id']}", 90, 300, "Beaucoup de recherches d'un coup. Patientez une minute.")
        try:
            _cache[cle] = (t, await lire(plateformes.jeton(base, pid)))
        except railway.ErreurRailway as e:
            raise HTTPException(502, f"Lecture impossible chez Railway : {e}") from None
    return _cache[cle][1]


Heures = Annotated[int, Query(ge=1, le=168)]


@app.get("/api/plateformes/{pid}/demandes")
async def lire_demandes(pid: str, compte: Compte, heures: Heures = 24):
    return await _analyser(pid, compte, ("demandes", heures), lambda j: analyse.demandes(j, heures))


@app.get("/api/plateformes/{pid}/messages")
async def lire_messages(pid: str, compte: Compte, heures: Heures = 24, niveau: Literal["", "erreur", "attention", "info"] = "",
                        service: Annotated[str, Query(max_length=100)] = "", texte: Annotated[str, Query(max_length=120)] = "", avant: float | None = None):
    demande = (heures, niveau, service, texte, avant)
    return await _analyser(pid, compte, ("messages", *demande), lambda j: analyse.messages(j, *demande), 8)


@app.get("/api/plateformes/{pid}/reseau")
async def lire_reseau(pid: str, compte: Compte, heures: Heures = 24):
    return await _analyser(pid, compte, ("reseau", heures), lambda j: flux.vue(base, pid, j, heures))


@app.get("/api/plateformes/{pid}/versions")
async def lire_versions(pid: str, compte: Compte):
    return await _analyser(pid, compte, ("versions",), lambda j: analyse.versions(base, pid, j))


class CleCloudflare(BaseModel):
    cle: str = Field(min_length=1, max_length=300)


@app.get("/api/plateformes/{pid}/domaine")
async def lire_domaine(pid: str, compte: Compte):
    p = mien(pid, compte)
    cle, t = ("domaine", p["site"]["url"]), time.time()
    if cle not in _cache or t - _cache[cle][0] > 600:
        limiter_sites(compte)
        _cache[cle] = (t, await cloudflare.domaine(p["site"]["url"]))
    return _cache[cle][1]


@app.post("/api/plateformes/{pid}/cloudflare")
async def brancher_cloudflare(pid: str, saisie: CleCloudflare, compte: Compte):
    p, cle = mien(pid, compte), saisie.cle.strip()
    limiter_sites(compte)
    couverts = []
    try:
        async with cloudflare.client_api() as c:
            zone = await cloudflare.trouver_zone(c, cle, p["site"]["url"])
            if not zone:
                raise HTTPException(422, f"Cette clé ne donne pas accès à {plateformes.hote(p['site']['url'])}. "
                                         "Vérifiez que ce domaine est dans votre compte Cloudflare.")
            await cloudflare.relever(c, cle, zone)  # la clé permet-elle vraiment de lire les chiffres ?
            # Une même clé couvre souvent plusieurs domaines : ne pas la redemander pour chaque site.
            for autre in plateformes.lister(base, compte["id"]):
                if autre["id"] == pid or (not autre["cf"]
                                          and await cloudflare.trouver_zone(c, cle, autre["site"]["url"])):
                    couverts.append(autre)
    except cloudflare.ErreurCloudflare as e:
        raise HTTPException(422, str(e)) from None
    for autre in couverts:
        plateformes.poser_cf(base, autre["id"], cle)
    await asyncio.gather(*(relever_cloudflare(autre) for autre in couverts))
    return {"sites": [autre["nom"] for autre in couverts]}


@app.delete("/api/plateformes/{pid}/cloudflare")
def debrancher_cloudflare(pid: str, compte: Compte):
    mien(pid, compte)
    plateformes.poser_cf(base, pid, "")
    return {"ok": True}


# ---------- Pages importantes, tâches automatiques, date du domaine ----------

class PageSuivie(BaseModel):
    nom: str = Field(min_length=1, max_length=60)
    adresse: str = Field(min_length=1, max_length=300)
    attendu: str = Field("", max_length=200)
    forcer: bool = False


class Tache(BaseModel):
    nom: str = Field(min_length=1, max_length=60)
    frequence: Literal["heure", "jour", "semaine", "mois"]


class Echeance(BaseModel):
    date: str = Field("", max_length=10)  # vide : retirer


def nomme(saisie):
    if not (nom := saisie.nom.strip()):
        raise HTTPException(422, "Donnez un nom.")
    return nom


@app.post("/api/plateformes/{pid}/pages", status_code=201)
async def suivre_page(pid: str, saisie: PageSuivie, compte: Compte):
    p, nom, attendu = mien(pid, compte), nomme(saisie), saisie.attendu.strip()
    limiter_sites(compte)
    try:
        url = await plateformes.normaliser(suivis.adresse(p, saisie.adresse))
    except ValueError as e:
        raise HTTPException(422, f"La page : {e}") from None
    r = await sondes.controler(url, attendu)
    if not r["ok"] and not saisie.forcer:
        raise HTTPException(409, f"Cette page ne répond pas bien : {r['detail']}.")
    mien(pid, compte)  # supprimé entre-temps ?
    page = propre(suivis.ajouter_page, base, pid, nom, url, attendu)
    enregistrer(int(time.time()), suivis.cible(page), r)
    return {"id": page["id"]}


@app.delete("/api/plateformes/{pid}/pages/{ident}")
def oublier_page(pid: str, ident: str, compte: Compte):
    mien(pid, compte)
    suivis.retirer_page(base, pid, ident)
    return {"ok": True}


@app.post("/api/plateformes/{pid}/taches", status_code=201)
def suivre_tache(pid: str, saisie: Tache, compte: Compte):
    mien(pid, compte)
    return {"id": propre(suivis.ajouter_tache, base, pid, nomme(saisie), saisie.frequence)}


@app.delete("/api/plateformes/{pid}/taches/{ident}")
def oublier_tache(pid: str, ident: str, compte: Compte):
    mien(pid, compte)
    suivis.retirer_tache(base, pid, ident)
    return {"ok": True}


@app.put("/api/plateformes/{pid}/echeance")
def dater_domaine(pid: str, saisie: Echeance, compte: Compte):
    p = mien(pid, compte)
    return {"sites": suivis.poser_echeance(base, p, propre(suivis.lire_echeance, saisie.date))}


@app.delete("/api/plateformes/{pid}")
def supprimer(pid: str, compte: Compte):
    mien(pid, compte)
    suivis.supprimer(base, pid)
    plateformes.supprimer(base, pid)
    memoire.evenements.pop(pid, None)
    return {"ok": True}


class Point(BaseModel):
    cle: str = Field(min_length=1, max_length=200)


async def recontroler(p, controle):
    """Refait un seul contrôle de sécurité. La date de l'audit complet ne change pas : il garde son rythme."""
    pid = p["id"]
    with seul(f"audit:{pid}") as libre:
        if libre:
            evites = set(base.etat(f"evites:{pid}", []))
            nouveaux = await securite.auditer(p, evites, controle)
            base.poser(f"evites:{pid}", sorted(evites))
            anciens = base.etat(f"controles:{pid}", [])
            refaits = {c["id"]: c for c in securite.completer(nouveaux, anciens)}
            base.ecrire("UPDATE etats SET valeur=? WHERE cle=?",
                        json.dumps([refaits.get(c["id"], c) for c in anciens], ensure_ascii=False), f"controles:{pid}")
    base.poser(f"verifie:{pid}", controle)
    alertes.appliquer(base, list(alertes.evaluer(base, memoire)))


@app.post("/api/plateformes/{pid}/verifier")
async def verifier(pid: str, point: Point, compte: Compte):
    """« Vérifier maintenant » : refait la seule mesure utile à ce problème, puis dit s'il est réglé."""
    p = mien(pid, compte)
    limiter(f"verifier:{compte['id']}", 20, 900)
    genre, _, suite = point.cle.partition(":")
    controle = suite.partition(":")[0] if genre == "securite" else None
    genre = controle if controle in ("certificat", "domaine", "django") else genre

    if genre == "securite":
        if controle not in {c["id"] for c in base.etat(f"controles:{pid}", [])}:
            raise HTTPException(409, "La première vérification de ce site n'est pas terminée. Réessayez dans quelques minutes.")
        if f"audit:{pid}" in _en_cours:
            raise HTTPException(409, "Une vérification complète de ce site est déjà en cours. Réessayez dans deux minutes.")
        limiter(f"audit:{pid}", 10, 3600, "Ce site vient d'être vérifié plusieurs fois. Réessayez dans une heure : "
                "trop de demandes le feraient bloquer par son hébergeur.")
        tache = asyncio.create_task(recontroler(p, controle))
        _taches.add(tache)
        tache.add_done_callback(_taches.discard)
        await asyncio.wait({tache}, timeout=15)  # presque tous les contrôles tiennent en quelques secondes
        if not tache.done():
            return {"etat": "en_cours"}
        tache.result()
        return {"etat": "en_cours", "fini": True}

    texte = ""
    if genre in ("panne", "filtre", "lenteur", "instable"):
        adresses = {c: r for c, _, _, r in plateformes.adresses(p)} | {suivis.cible(x): x for x in suivis.pages(base, pid)}
        if suite not in adresses:
            raise HTTPException(404, "Cette adresse n'est plus surveillée.")
        r = await sondes.controler_avec_reprise(adresses[suite]["url"], adresses[suite]["attendu"])
        if not r["ok"] and not await sondes.internet_ok():
            raise HTTPException(503, "Monitor n'a plus accès à Internet : impossible de vérifier pour le moment.")
        enregistrer(int(time.time()), suite, r)
        texte = f"Réponse en {r['ms']} ms." if r["ok"] and not r["detail"] else r["detail"]
    elif genre == "certificat":
        for g in ("site", "api"):
            if p[g] and (j := await sondes.jours_certificat(p[g]["url"])) is not None:
                base.poser(f"certificat:{pid}:{g}", j)
    elif genre == "domaine":
        if (j := await sondes.jours_domaine(urlsplit(p["site"]["url"]).hostname)) is not None:
            base.poser(f"domaine:{pid}", j)
    elif genre in ("source_stats", "admins", "inscriptions", "paiements", "django"):
        if p["stats"]:
            await relever_stats(p)
            texte = base.etat(f"source_stats:{pid}", {"erreur": ""})["erreur"]
    elif p["jeton"] and genre != "tache":
        await relever_railway(p)
        texte = base.etat(f"source:{pid}", {"erreur": ""})["erreur"]

    alertes.appliquer(base, list(alertes.evaluer(base, memoire)))
    if controle:
        ton = next((c["ton"] for c in securite.bilan(base, p)["controles"] if c["id"] == controle), "inconnu")
        etat = {"ok": "regle", "inconnu": "inconnu"}.get(ton, "reste")
    else:
        etat = "reste" if base.un("SELECT 1 FROM alertes WHERE cle=? AND plateforme=? AND fin IS NULL", point.cle, pid) else "regle"
    return {"etat": etat, "texte": texte}


@app.post("/api/alertes/{aid}/acquitter")
def acquitter(aid: int, compte: Compte):
    base.ecrire(f"UPDATE alertes SET acquittee=1 WHERE id=? AND {A_MOI}", aid, compte["id"])
    return {"ok": True}


@app.post("/api/test-alerte")
async def test_alerte(compte: Compte):
    if not alertes.email_configure():
        raise HTTPException(409, "L'envoi d'e-mails n'est pas encore activé sur ce service.")
    if not compte["verifie"]:
        raise HTTPException(409, "Confirmez d'abord votre adresse e-mail.")
    limiter(f"test:{compte['id']}", 3, 900)
    erreur = await alertes.envoyer("[TEST] Monitor", "🔔 Ceci est un essai : les alertes de Monitor arrivent bien.", compte["email"])
    base.ecrire("UPDATE comptes SET envoi=? WHERE id=?", erreur, compte["id"])
    if erreur:
        raise HTTPException(502, erreur if compte["admin"] else "L'e-mail n'est pas parti. Réessayez dans quelques minutes.")
    return {"ok": True}
