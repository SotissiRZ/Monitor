import asyncio
import json
import os
import re
import sqlite3
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

os.environ.update(MOT_DE_PASSE="mot-de-passe-de-test", COMPTE_ADMIN="admin@test.fr", BREVO_API_KEY="", ALERTE_EMAIL_DE="")
import tempfile
os.environ["DONNEES"] = tempfile.mkdtemp()

import httpx
import pytest
from fastapi.testclient import TestClient

from app import (
    alertes, analyse, analyste, cloudflare, comptes, config, courbes, courriel, explications, flux, main, plateformes, railway,
    rapport, reseau, securite, sondes, stats, suivis, visites,
)
from app.base import Base

ZF = next(p for p in config.PLATEFORMES_INITIALES if p["id"] == "zinafast")
T = int(time.time())


@pytest.fixture
def base():
    b = Base(":memory:")
    plateformes.amorcer(b)
    comptes.amorcer(b)
    b.ecrire("UPDATE plateformes SET jeton=? WHERE id='zinafast'", plateformes.chiffrer("x"))
    return b


@pytest.fixture(autouse=True)
def sans_limite():
    comptes._essais.clear()
    securite.PAUSE = 0


def client(email="admin@test.fr", mdp="mot-de-passe-de-test"):
    """Navigateur connecté. Un compte inconnu est créé."""
    c = TestClient(main.app)  # sans « with » : la surveillance ne démarre pas
    if c.post("/api/connexion", json={"email": email, "mot_de_passe": mdp}).status_code != 200:
        assert c.post("/api/comptes", json={"email": email, "mot_de_passe": mdp, "prenom": "Zed", "nom": "Test"}).status_code == 201
    return c


def mesure(base, ts, ok, ms=300, cible="zinafast:site"):
    base.ecrire("INSERT INTO mesures VALUES(?,?,?,?,?,?)", ts, cible, ok, 200 if ok else 503, ms, "" if ok else "réponse HTTP 503")


def passe(base, t=T, mem=None):
    alertes.appliquer(base, list(alertes.evaluer(base, mem or railway.Memoire(), t)), t)
    return {a["cle"]: a for a in base.lire("SELECT * FROM alertes WHERE fin IS NULL")}


def log(i, path="/", code=200, ip="1.1.1.1", methode="GET", ua="Mozilla/5.0", host="www.zinafast.com", age=10):
    ts = datetime.fromtimestamp(T - age, UTC).strftime("%Y-%m-%dT%H:%M:%S.123456789Z")
    return dict(requestId=str(i), timestamp=ts, host=host, path=path, method=methode, httpStatus=code, srcIp=ip, clientUa=ua, totalDuration=50)


def test_panne_puis_retablissement(base):
    mesure(base, T - 120, 1); mesure(base, T - 60, 0)
    assert "panne:zinafast:site" not in passe(base)          # un seul échec : on attend
    mesure(base, T, 0)
    a = passe(base)["panne:zinafast:site"]
    assert a["gravite"] == "critique" and a["a_envoyer"] == "debut"
    base.ecrire("UPDATE alertes SET a_envoyer='', envoyee=?", T)
    assert passe(base, T + 60)["panne:zinafast:site"]["a_envoyer"] == ""        # pas de répétition
    assert passe(base, T + 500)  # toujours ouverte
    mesure(base, T + 600, 1)
    assert "panne:zinafast:site" not in passe(base, T + 600)
    assert base.un("SELECT a_envoyer FROM alertes WHERE cle='panne:zinafast:site'") == "fin"


def test_sans_mesure_recente_l_alerte_reste_ouverte(base):
    mesure(base, T - 60, 0); mesure(base, T, 0)
    passe(base)
    assert "panne:zinafast:site" in passe(base, T + 5000)


def test_rappel_critique_sauf_si_acquittee(base):
    mesure(base, T + 3500, 0); mesure(base, T + 3600, 0)
    passe(base, T + 3600)
    base.ecrire("UPDATE alertes SET a_envoyer='', envoyee=?", T)
    assert passe(base, T + 3601)["panne:zinafast:site"]["a_envoyer"] == "rappel"
    base.ecrire("UPDATE alertes SET a_envoyer='', acquittee=1")
    assert passe(base, T + 3602)["panne:zinafast:site"]["a_envoyer"] == ""


def test_lenteur(base):
    for i in range(10):
        mesure(base, T - i * 55, 1, 4000)
    assert "lenteur:zinafast:site" in passe(base)


def test_hygiene(base):
    base.poser("certificat:zinafast:site", 2)
    base.poser("domaine:zinafast", 20)
    base.poser("controles:zinafast", [
        {"id": "fichiers", "nom": "Fichiers sensibles", **securite.resultat("critique", "Exposés", "https://x/.env", "Bloquer")},
        {"id": "entetes", "nom": "En-têtes", **securite.resultat("moyenne", "0 sur 6", "CSP", "Ajouter")},
        {"id": "cors", "nom": "CORS", **securite.resultat("inconnu", "Inconnu", "")}])
    o = passe(base)
    assert o["certificat:zinafast:site"]["gravite"] == "critique"
    assert o["domaine:zinafast"]["gravite"] == "moyenne" and o["securite:fichiers:zinafast"]["gravite"] == "critique"
    assert "securite:entetes:zinafast" not in o               # une amélioration se lit dans l'interface, sans e-mail
    b = securite.bilan(base, ZF)
    assert b["note"] == 100 - 40 - 5 - 40 - 5 and len(b["controles"]) == 5
    assert securite.bilan(base, {**ZF, "id": "autre"})["note"] is None


def test_journaux_trafic_visiteurs_attaques(base):
    mem, fin = railway.Memoire(), T // 300 * 300 + 300
    logs = [log(1), log(2, "/salons?x=1"), log(3, "/_next/static/a.js"), log(4, ua="Googlebot"), log(5, ip="2.2.2.2"),
            log(6, ua="Monitor/1.0"), log(7, ua="ZSR-Monitor/1.0"), log(8, age=5000)]
    logs += [log(100 + i, f"/.env{i}", 404, "6.6.6.6") for i in range(12)]
    logs += [log(200 + i, "/api/auth/login", 401, "7.7.7.7", "POST", host="api.zinafast.com") for i in range(12)]
    railway.analyser(base, mem, ZF, logs, fin - 1200, fin)
    n = {r["nom"]: r["n"] for r in base.lire("SELECT nom, SUM(valeur) n FROM series GROUP BY nom")}
    assert (n["2xx"], n["4xx"], n["attaque_scan"], n["attaque_connexion"]) == (5, 24, 12, 12)
    assert base.un("SELECT COUNT(*) FROM series WHERE nom='trafic'") == 4        # les tranches calmes valent zéro
    assert base.un("SELECT COUNT(*) FROM visites") == 2
    assert "1.1.1.1" not in "\n".join(base.cx.iterdump())
    o = passe(base, T, mem)
    assert "6.6.6.6" in o["scan:zinafast"]["detail"] and "7.7.7.7" in o["connexions:zinafast"]["detail"]


def test_admin_django():
    assert railway.echec_connexion(log(1, "/admin/login/?next=/admin/", 200, methode="POST"))
    assert not railway.echec_connexion(log(1, "/admin/login/", 302, methode="POST"))


def test_ressources_erreurs_et_source_perimee(base):
    s = {"nom": "db", "deploiement": "1", "statut": "CRASHED", "cpu": 10, "memoire": 91, "memoire_mo": 1, "disque": 96}
    base.poser("railway:zinafast", {"services": [s], "tronque": False})
    for nom, n in (("2xx", 80), ("5xx", 20)):
        base.ecrire("INSERT INTO series VALUES(?,?,?,?,?)", T - 5, "zinafast", "", nom, n)
    o = passe(base)
    assert {"deploiement:zinafast:db", "memoire:zinafast:db", "disque:zinafast:db", "erreurs:zinafast"} <= o.keys()
    assert o["disque:zinafast:db"]["gravite"] == "critique" and "cpu:zinafast:db" not in o
    base.poser("source:zinafast", {"echecs": 3, "erreur": "Not Authorized"})
    o = passe(base, T + 5000)
    assert "source:zinafast" in o and "disque:zinafast:db" in o


def test_collecte_railway_complete(base, monkeypatch):
    async def faux(c, jeton, requete, **v):
        if requete is railway.Q_JETON:
            return {"projectToken": {"projectId": "p", "environmentId": "e"}}
        if requete is railway.Q_ENV:
            return {"environment": {
                "serviceInstances": {"edges": [
                    {"node": {"serviceId": "a", "serviceName": "web", "latestDeployment": {"id": "d", "status": "SUCCESS"},
                              "domains": {"customDomains": [{"domain": "x"}], "serviceDomains": []}}},
                    {"node": {"serviceId": "b", "serviceName": "pg", "latestDeployment": None, "domains": None}}]},
                "volumeInstances": {"edges": [{"node": {"serviceId": "b", "currentSizeMB": 50, "sizeMB": 100}}]}}}
        if requete is railway.Q_METRIQUES:
            return {"metrics": [{"measurement": m, "tags": {"serviceId": "a"}, "values": [{"ts": 1, "value": 9}, {"ts": 2, "value": x}]}
                                for m, x in (("CPU_USAGE", 1), ("CPU_LIMIT", 8), ("MEMORY_USAGE_GB", .5), ("MEMORY_LIMIT_GB", 1))]}
        assert v["a"].endswith("Z") and v["n"] == railway.PAR_PAGE               # sans ancre, l'API ne rend que la dernière minute
        return {"httpLogs": [log(1, "/", age=400), log(2, "/x", 500, age=400)]}
    monkeypatch.setattr(railway, "_appel", faux)
    r = asyncio.run(railway.collecter(base, railway.Memoire(), ZF, "jeton"))
    asyncio.run(railway.collecter(base, railway.Memoire(), ZF, "jeton"))        # redémarrage : rien n'est compté deux fois
    web, pg = r["services"]
    assert (web["cpu"], web["memoire"], pg["disque"], pg["cpu"]) == (12.5, 50.0, 50.0, None)
    assert base.un("SELECT SUM(valeur) FROM series WHERE nom='5xx'") == 1
    assert base.un("SELECT MAX(valeur) FROM series WHERE nom='pct_5xx'") == 50 and base.un("SELECT MAX(valeur) FROM series WHERE nom='trafic'") == .4


def test_notification_reessayee_puis_vidée(base, monkeypatch):
    mesure(base, T - 60, 0); mesure(base, T, 0); passe(base)
    envois, reponses = [], ["panne Brevo", ""]

    async def faux(sujet, texte, page, a):
        assert a == "admin@test.fr"
        envois.append(texte)
        return reponses.pop(0)
    monkeypatch.setattr(alertes, "envoyer", faux)
    monkeypatch.setattr(alertes, "email_configure", lambda: True)
    for _ in range(3):
        asyncio.run(alertes.notifier(base, T))
    assert base.un("SELECT envoi FROM comptes") == ""
    assert len(envois) == 2 and "URGENT" in envois[0] and "À faire :" in envois[0]


def test_acces():
    c = TestClient(main.app)  # sans « with » : la surveillance ne démarre pas
    assert c.get("/sante").status_code == 200
    assert c.post("/api/plateformes", json={"nom": "x", "site": "https://x.com"}).status_code == 401
    assert c.delete("/api/plateformes/zinafast").status_code == 401
    for url in ("/api/etat", "/api/plateformes/zinafast"):
        assert c.get(url).status_code == 401
    assert c.post("/api/test-alerte").status_code == 401
    assert c.get("/api/etat", headers={"Cookie": "session=99999999999.faux"}).status_code == 401
    assert c.post("/api/connexion", json={"email": "admin@test.fr", "mot_de_passe": "non"}).status_code == 403
    c = client()
    assert len(c.get("/api/etat").json()["plateformes"]) == len(config.PLATEFORMES_INITIALES)
    assert c.get("/api/plateformes/zinafast?heures=168").status_code == 200
    assert c.get("/api/plateformes/inconnue").status_code == 404
    assert c.post("/api/test-alerte").status_code == 409
    for _ in range(12):
        r = c.post("/api/connexion", json={"email": "admin@test.fr", "mot_de_passe": "non"})
    assert r.status_code == 429


def test_gestion_des_sites(monkeypatch):
    resultat = {"ok": False, "code": 500, "ms": 5, "detail": "réponse HTTP 500"}

    async def controler(url, attendu=None):
        return resultat

    async def rien(*_):
        return None

    async def adresse(url):
        return url
    monkeypatch.setattr(sondes, "controler", controler)
    monkeypatch.setattr(main, "hygiene", rien)
    monkeypatch.setattr(main, "relever_railway", rien)
    monkeypatch.setattr(railway, "verifier_jeton", rien)
    monkeypatch.setattr(plateformes, "normaliser", adresse)
    c = client()
    fiche = {"nom": "Éduca Pro", "site": "https://educa.test/", "jeton": "secret-railway"}
    assert c.post("/api/plateformes", json=fiche).status_code == 409             # injoignable : on prévient
    assert c.post("/api/plateformes", json={**fiche, "forcer": True}).status_code == 201
    pid = c.post("/api/plateformes", json={**fiche, "forcer": True}).json()["id"]
    assert re.fullmatch(r"educa-pro-[0-9a-f]{8}", pid)
    assert "secret-railway" not in c.get("/api/etat").text and "secret-railway" not in "\n".join(main.base.cx.iterdump())
    assert plateformes.jeton(main.base, pid) == "secret-railway"
    resultat.update(ok=True, detail="")
    assert c.put(f"/api/plateformes/{pid}", json={"nom": "Educa", "site": "https://educa.test/"}).status_code == 200
    p = plateformes.trouver(main.base, pid)
    assert p["nom"] == "Educa" and p["jeton"]                                    # jeton vide : conservé
    c.put(f"/api/plateformes/{pid}", json={"nom": "Educa", "site": "https://educa.test/", "retirer_jeton": True})
    assert not plateformes.trouver(main.base, pid)["jeton"]
    for pid in [p["id"] for p in c.get("/api/etat").json()["plateformes"] if p["id"].startswith("educa")]:
        assert c.delete(f"/api/plateformes/{pid}").status_code == 200
    assert main.base.un("SELECT COUNT(*) FROM mesures WHERE cible LIKE 'educa%'") == 0


@pytest.mark.parametrize("url", ["http://example.com", "https://127.0.0.1", "https://10.0.0.1/", "https://localhost",
                                 "https://a:b@example.com", "https://example.com:22", "https://[::1]/", "https://169.254.169.254/"])
def test_adresses_refusees(url):
    with pytest.raises(ValueError):
        asyncio.run(plateformes.normaliser(url))


def test_site_supprime_ne_revient_pas(base):
    plateformes.supprimer(base, "discame")
    plateformes.amorcer(base)
    assert not plateformes.trouver(base, "discame")


def test_journaux_page_par_page(monkeypatch):
    lignes = [log(i, age=i) for i in range(25)]

    async def faux(c, jeton, requete, d, a, n):
        ancre = railway.horodatage(a)
        return {"httpLogs": [x for x in lignes if railway.horodatage(x["timestamp"]) <= ancre][:n]}
    monkeypatch.setattr(railway, "_appel", faux)
    monkeypatch.setattr(railway, "PAR_PAGE", 10)
    lus, coupe = asyncio.run(railway.lire_journaux(None, "j", "d", T - 9999, T + 1))
    assert len(lus) == 25 and not coupe
    lus, _ = asyncio.run(railway.lire_journaux(None, "j", "d", T - 5, T + 1))
    assert len(lus) == 10                                                        # assez loin : on s'arrête
    monkeypatch.setattr(railway, "PAGES_MAX", 2)
    assert asyncio.run(railway.lire_journaux(None, "j", "d", T - 9999, T + 1))[1]


def test_base_partagee_entre_fils(base):
    with ThreadPoolExecutor(8) as fils:
        res = list(fils.map(lambda i: plateformes.lister(base) if i % 2 else base.etat("amorce"), range(4000)))
    assert all(r is True or len(r) == len(config.PLATEFORMES_INITIALES) for r in res)


def test_courbes(base):
    t0 = T // 3600 * 3600 - 86400
    for i in range(600):
        if not 200 <= i < 300:                                       # moniteur arrêté : trou
            mesure(base, t0 + i * 60, i not in (50, 51), 100 + i % 10 * 100)
    for i in range(12):
        for nom, v in (("2xx", 90), ("3xx", 0), ("4xx", 0), ("5xx", 10), ("p95", 250), ("trafic", 20), ("pct_4xx", 0), ("pct_5xx", 10)):
            base.ecrire("INSERT INTO series VALUES(?,?,?,?,?)", t0 + i * 300, "zinafast", "", nom, v)
        for service in ("web", "db"):
            base.ecrire("INSERT INTO series VALUES(?,?,?,?,?)", t0 + i * 300, "zinafast", service, "cpu", 40)
    p = plateformes.trouver(base, "zinafast")
    d = courbes.construire(base, p, t0, t0 + 3600)
    g = {x["id"]: x for x in d["graphes"]}
    site = g["reponse"]["series"][0]
    assert g["reponse"]["pas"] == 60 and site["moy"][50] is None and site["moy"][49] == 1000
    assert site["stats"]["min"] == 100 and site["stats"]["max"] == 1000 and d["echecs"] == [t0 + 3000, t0 + 3060]
    assert g["trafic"]["series"][0]["moy"][0] == 20 and g["erreurs"]["series"][0]["moy"][0] == 10
    assert [s["nom"] for s in g["cpu"]["series"]] == ["db", "web"] and "disque" not in g
    long = courbes.construire(base, p, t0, t0 + 86400)["graphes"][0]
    assert long["pas"] == 300 and len(long["temps"]) == len(long["series"][0]["moy"]) <= 321
    i = long["temps"].index(t0 + 200 * 60)
    assert long["series"][0]["moy"][i] is None and long["temps"][i + 1] == t0 + 300 * 60
    assert courbes.choisir_pas(90 * 86400) == 43200


def test_api_courbes():
    c = TestClient(main.app)
    url = "/api/plateformes/zinafast/courbes"
    assert c.get(url, params={"debut": T - 3600, "fin": T}).status_code == 401
    c = client()
    assert c.get(url, params={"debut": T - 3600, "fin": T}).json()["graphes"][0]["id"] == "reponse"
    assert c.get(url, params={"debut": T - 10, "fin": T}).status_code == 422
    assert c.get("/api/plateformes/inconnue/courbes", params={"debut": T - 3600, "fin": T}).status_code == 404


def test_envoi_brevo(monkeypatch):
    for nom, v in (("BREVO_API_KEY", "xkeysib-test"), ("ALERTE_EMAIL_DE", "alertes@zsr.test")):
        monkeypatch.setenv(nom, v)
    recues, reponse = [], httpx.Response(201, json={"messageId": "1"})
    vrai = httpx.AsyncClient

    def repondre(requete):
        recues.append(requete)
        return reponse
    monkeypatch.setattr(alertes.httpx, "AsyncClient", lambda **kw: vrai(transport=httpx.MockTransport(repondre), **kw))
    assert alertes.email_configure() and asyncio.run(alertes.envoyer("Sujet", "texte", "<p>page</p>", "a@zsr.test")) == ""
    corps = json.loads(recues[0].content)
    assert recues[0].headers["api-key"] == "xkeysib-test" and str(recues[0].url) == "https://api.brevo.com/v3/smtp/email"
    assert corps["to"] == [{"email": "a@zsr.test"}] and (corps["textContent"], corps["htmlContent"]) == ("texte", "<p>page</p>")
    reponse = httpx.Response(401, json={"message": "Key not found"})
    erreur = asyncio.run(alertes.envoyer("Sujet", "x", "x", "a@zsr.test"))
    assert "Key not found" in erreur and "xkeysib" not in erreur


def test_modele_des_emails():
    a = {"cle": "panne:x:site", "plateforme": "x", "nom": "<b>Site</b>", "titre": "<b>Site</b> : le site ne répond plus", "gravite": "critique",
         "detail": "<script>1</script>\nligne 2", "action": "Redémarrez-le.", "debut": T, "fin": None, "a_envoyer": "debut"}
    sujet, texte, page = courriel.alertes([a, {**a, "fin": T + 600, "a_envoyer": "fin"}])
    assert sujet == "Urgent · <b>Site</b> : le site ne répond plus (et 1 autre)"
    assert "<script>" not in page and "<b>" not in page and "&lt;script&gt;" in page and "<br>ligne 2" in page
    assert page.count("Voir les étapes") == 1 and "/#/resoudre/x/panne%3Ax%3Asite" in page and "/#/resoudre/x/panne%3Ax%3Asite" in texte
    assert "Il a duré 10 min" in page and "Il a duré 10 min" in texte
    emoji = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]")
    essai = courriel.essai()
    assert "resoudre" not in essai[1] + essai[2]
    for e in ((sujet, texte, page), essai, courriel.lien_compte("x", True), courriel.lien_compte("x", False)):
        assert not emoji.search("".join(e))
    for existe in (True, False):
        assert all("https://m.test/#/lien/abc" in v for v in courriel.lien_compte("https://m.test/#/lien/abc", existe)[1:])


def test_comparaison_et_barres(base):
    for pid in ("discame", "zinafast"):
        for i in range(5):
            mesure(base, T - i * 60, 1, 200, f"{pid}:site")
    g = courbes.comparer(base, 1, T - 3600, T)["graphes"][0]
    assert {s["nom"]: (s["stats"] or {}).get("moy") for s in g["series"]} == {
        p["nom"]: {"Discame": 200, "ZinaFast": 200}.get(p["nom"]) for p in config.PLATEFORMES_INITIALES}
    c = TestClient(main.app)
    assert c.get("/api/comparaison", params={"debut": T - 3600, "fin": T}).status_code == 401
    c = client()
    assert c.get("/api/comparaison", params={"debut": T - 3600, "fin": T}).status_code == 200
    cible = c.get("/api/etat").json()["plateformes"][0]["cibles"][0]
    assert len(cible["barre"]) == 24 and len(c.get("/api/plateformes/zinafast").json()["jours"]["site"]) == 30


# ---------- Audit de sécurité ----------

def audit(monkeypatch, repondre, preuve=True, api="https://api.ex.test/sante"):
    """Lance l'audit contre un faux site ; `repondre(requête)` rend une réponse httpx."""
    monkeypatch.setattr(securite, "client", lambda **kw: httpx.AsyncClient(transport=httpx.MockTransport(repondre), follow_redirects=kw["follow_redirects"]))
    monkeypatch.setattr(securite, "_accepte_ancien_tls", lambda hote: hote.startswith("api."))
    p = {"site": {"url": "https://www.ex.test/"}, "api": {"url": api}, "preuve": preuve}
    return {c["id"]: c for c in asyncio.run(securite.auditer(p))}


def test_audit_discret(monkeypatch):
    """Ni rafale, ni page demandée plusieurs fois : sinon l'hébergeur bloque la surveillance."""
    monkeypatch.setattr(securite, "PAUSE", .01)
    recues = []

    def repondre(q):
        recues.append((q.url.host, time.monotonic(), str(q.url)))
        return httpx.Response(200, json={"Status": 3}) if q.url.host == "dns.google" else httpx.Response(404)
    audit(monkeypatch, repondre)
    site = [t for h, t, _ in recues if h == "www.ex.test"]
    assert len(site) > 20 and site[-1] - site[0] >= .01 * (len(site) - 1) * .9
    assert max(Counter(u for *_, u in recues if "/admin/login/" in u).values()) == 1


def test_audit_cesse_des_que_l_hebergeur_bloque(monkeypatch):
    recues = []

    def repondre(q):
        if q.url.host == "dns.google":
            return httpx.Response(200, json={"Status": 3})
        recues.append(q.url.path)
        return httpx.Response(403, headers={"x-vercel-mitigated": "challenge"}) if ".env" in q.url.path else httpx.Response(200, text="ok")
    evites = set()
    p = {"site": {"url": "https://www.ex.test/"}, "api": None, "preuve": 1}
    monkeypatch.setattr(securite, "client", lambda **k: httpx.AsyncClient(transport=httpx.MockTransport(repondre), **k))
    monkeypatch.setattr(securite, "_accepte_ancien_tls", lambda h: False)
    asyncio.run(securite.auditer(p, evites))
    assert evites == {"www.ex.test"} and sum(".env" in c for c in recues) == 1
    recues.clear()
    r = {c["id"]: c["ton"] for c in asyncio.run(securite.auditer(p, evites))}
    assert set(recues) == {"/"}                                       # plus que la page que voit un visiteur
    assert r["fichiers"] == "inconnu" and r["entetes"] == "moyenne" and r["cookies"] == "ok"


def test_redemarrage_sans_nouvel_audit(monkeypatch):
    faits = []

    async def noter(p):
        faits.append(p["id"])
        main.base.poser(f"controles:{p['id']}", [])
    monkeypatch.setattr(main, "hygiene", noter)
    client()
    asyncio.run(main.cycle_hygiene())
    n = len(faits)
    asyncio.run(main.cycle_hygiene())
    assert n and len(faits) == n


def test_audit_site_mal_protege(monkeypatch):
    cle = "sk_live_" + "a" * 24

    def repondre(q):
        h, chemin = q.url.host, q.url.path
        if h == "dns.google":
            return httpx.Response(200, json={"Status": 3})
        if chemin == "/.env":
            return httpx.Response(200, text="SECRET_KEY=abc")
        if chemin == "/app.js":
            return httpx.Response(200, text=f'x="{cle}"')
        if chemin == "/app.js.map":
            return httpx.Response(200, text='{"version":3}')
        if chemin == "/admin/login/":
            return httpx.Response(200, text="csrfmiddlewaretoken", headers={"set-cookie": "sessionid=1; Path=/"})
        if chemin == "/api/version/":
            return httpx.Response(200, text='{"keys_detected":{}}')
        if chemin == "/openapi.json":
            return httpx.Response(200, text='{"openapi": "3.1"}')
        if chemin == "/uploads/":
            return httpx.Response(200, text="<title>Index of /uploads</title>")
        if "inexistante" in chemin:
            return httpx.Response(404, text="DEBUG = True")
        if chemin in ("/", "/sante"):
            return httpx.Response(200, text='<script src="/app.js"></script>', headers={
                "access-control-allow-origin": q.headers.get("origin", ""), "access-control-allow-credentials": "true", "server": "nginx/1.18"})
        return httpx.Response(404)
    r = audit(monkeypatch, repondre)
    assert {i for i, c in r.items() if c["ton"] == "critique"} == {"fichiers", "cles", "debug"}
    assert {i for i, c in r.items() if c["ton"] == "haute"} == {"https", "cors", "repertoires"}
    assert {i for i, c in r.items() if c["ton"] == "moyenne"} == set(r) - {"fichiers", "cles", "debug", "https", "cors", "repertoires"}
    assert cle not in json.dumps(r) and "abc" not in json.dumps(r)               # jamais la valeur du secret
    assert all(c["corriger"] and c["technique"] for c in r.values())


def test_audit_site_sain(monkeypatch):
    def repondre(q):
        if q.url.host == "dns.google":
            t = "v=DMARC1; p=reject" if q.url.params["name"].startswith("_dmarc") else "v=spf1 -all"
            return httpx.Response(200, json={"Status": 0, "Answer": [{"type": 16, "data": f'"{t}"'}]})
        if q.url.scheme == "http":
            return httpx.Response(308, headers={"location": "https://www.ex.test/"})
        if q.url.path in ("/", "/sante"):
            return httpx.Response(200, text="<html>", headers={
                "strict-transport-security": "x", "content-security-policy": "frame-ancestors 'none'", "x-content-type-options": "nosniff",
                "referrer-policy": "x", "permissions-policy": "x", "cf-ray": "1", "server": "cloudflare"})
        return httpx.Response(200, text="<html>page introuvable</html>")         # un 200 sur tout n'est pas une fuite
    r = audit(monkeypatch, repondre)
    assert {i for i, c in r.items() if c["ton"] != "ok"} == {"chiffrement"}


def test_audit_impossible_reste_inconnu(monkeypatch):
    def repondre(q):
        raise httpx.ConnectTimeout("lent")
    assert {c["ton"] for i, c in audit(monkeypatch, repondre).items() if i != "chiffrement"} == {"inconnu"}


def test_audit_nouveaux_controles(monkeypatch):
    """Fichier de config avec secret, page phpinfo et dossier listé : les nouveaux contrôles réagissent."""
    def repondre(q):
        if q.url.host == "dns.google":
            return httpx.Response(200, json={"Status": 3})
        chemin = q.url.path
        if chemin == "/config.json":
            return httpx.Response(200, text='{"database_url": "postgres://u:motdepasse@h/db"}')
        if chemin == "/phpinfo.php":
            return httpx.Response(200, text="<title>phpinfo()</title>")
        if chemin == "/backup/":
            return httpx.Response(200, text="<html><h1>Index of /backup</h1></html>")
        return httpx.Response(200, text="<html>page introuvable</html>")            # soft-404 partout ailleurs
    r = audit(monkeypatch, repondre)
    assert r["fichiers"]["ton"] == "critique" and "/config.json" in r["fichiers"]["technique"]
    assert r["diagnostic"]["ton"] == "moyenne" and "/phpinfo.php" in r["diagnostic"]["technique"]
    assert r["repertoires"]["ton"] == "haute" and "/backup/" in r["repertoires"]["technique"]
    assert "motdepasse" not in json.dumps(r)                                        # jamais la valeur du secret


def test_version_django():
    assert securite.version_django("5.0.6", "2026-12")["ton"] == "haute"
    assert securite.version_django("5.2.17", "2026-12")["ton"] == "ok"
    assert securite.version_django("3.2", "2026-12")["ton"] == "haute" and securite.version_django("9.0", "2026-12")["ton"] == "inconnu"


# ---------- Utilisateurs ----------

def releve(admins=2, h24=1, j30=30):
    return {"utilisateurs": {"total": 500, "inscrits": {"h24": h24, "j7": 7, "j30": j30}, "connectes": None, "par_jour": []},
            "activite": [], "administrateurs": admins, "django": "5.2.17"}


def test_alertes_utilisateurs(base):
    base.ecrire("UPDATE plateformes SET stats='https://x/' WHERE id='zinafast'")
    stats.enregistrer(base, "zinafast", releve())
    assert not {"admins:zinafast", "inscriptions:zinafast"} & passe(base).keys()
    stats.enregistrer(base, "zinafast", releve(admins=3, h24=60, j30=90))
    o = passe(base)
    assert o["admins:zinafast"]["gravite"] == "haute" and "inscriptions:zinafast" in o
    base.ecrire("UPDATE alertes SET acquittee=1 WHERE cle='admins:zinafast'")
    assert "admins:zinafast" not in passe(base)                                   # accepté par l'utilisateur
    base.poser("source_stats:zinafast", {"echecs": 3, "erreur": "404"})
    assert "source_stats:zinafast" in passe(base)
    c = courbes.construire(base, plateformes.trouver(base, "zinafast"), T - 3600, T + 60)
    assert "utilisateurs" in [g["id"] for g in c["graphes"]]


def test_paiements_arretes(base):
    base.ecrire("UPDATE plateformes SET stats='https://x/' WHERE id='zinafast'")

    def alerte(**v):
        paiements = {"dernier": T - 7200, "silence": 7200, "clients_sans_succes": 0, "essais": 100, "reussis": 60, "semaines": [0, 0, 0, 0], **v}
        r = stats.Releve.model_validate({**releve(), "paiements": paiements}).model_dump()
        stats.enregistrer(base, "zinafast", r)
        return passe(base).get("paiements:zinafast")

    assert not alerte()                                                     # peu de ventes à ces heures : silence normal
    assert not alerte(clients_sans_succes=4)                                # quelques abandons, comme d'habitude
    assert not alerte(semaines=[9, 12, 4, 8])                               # une semaine creuse suffit à douter
    a = alerte(semaines=[9, 12, 6, 8])
    assert a["gravite"] == "moyenne" and "de 6 à 12" in a["detail"] and "2 h 00" in a["detail"]
    a = alerte(clients_sans_succes=9)                                       # la même alerte s'aggrave
    assert a["gravite"] == "critique" and a["detail"].startswith("9 clients") and "prestataire de paiement" in a["action"]
    assert alerte()                                                         # sans nouveau paiement, pas de faux « c'est réglé »
    base.poser("source_stats:zinafast", {"echecs": 1, "erreur": "404"})
    assert alerte(dernier=T)                                                # connecteur muet : on ne sait pas
    base.poser("source_stats:zinafast", {"echecs": 0, "erreur": ""})
    assert not alerte(dernier=T, silence=0)
    assert not alerte(clients_sans_succes=3, essais=10, reussis=5) and alerte(clients_sans_succes=8, essais=10, reussis=5)


def test_releve_ne_garde_que_des_nombres(monkeypatch):
    recu = {}

    def repondre(q):
        recu["auth"] = q.headers["authorization"]
        if q.url.path == "/ok":
            return httpx.Response(200, json={**releve(), "emails": ["x@y.test"]})
        return httpx.Response(404 if q.url.path == "/non" else 200, text="<html>")
    monkeypatch.setattr(stats, "client", lambda **kw: httpx.AsyncClient(transport=httpx.MockTransport(repondre)))
    r = asyncio.run(stats.lire("https://x.test/ok", "cle"))
    assert "emails" not in r and r["utilisateurs"]["total"] == 500 and recu["auth"] == "Bearer cle"
    for chemin in ("non", "html"):
        with pytest.raises(stats.ErreurStats):
            asyncio.run(stats.lire(f"https://x.test/{chemin}", "cle"))


def test_cle_enregistree_jamais_envoyee_ailleurs(monkeypatch):
    async def mesure_ok(*_):
        return {"ok": True, "code": 200, "ms": 5, "detail": ""}

    async def rien(*_):
        return None

    async def adresse(url):
        return url
    for objet, nom, f in ((sondes, "controler", mesure_ok), (main, "hygiene", rien), (main, "relever_stats", rien),
                          (stats, "lire", rien), (plateformes, "normaliser", adresse)):
        monkeypatch.setattr(objet, nom, f)
    c = client()
    f = {"nom": "Boutik", "site": "https://b.test/", "stats": "https://b.test/s/"}
    assert c.post("/api/plateformes", json=f).status_code == 422
    pid = c.post("/api/plateformes", json={**f, "cle_stats": "cle-tres-secrete"}).json()["id"]
    assert "cle-tres-secrete" not in c.get("/api/etat").text and plateformes.cle_stats(main.base, pid) == "cle-tres-secrete"
    assert c.put(f"/api/plateformes/{pid}", json=f).status_code == 200           # même adresse : clé conservée
    assert plateformes.cle_stats(main.base, pid) == "cle-tres-secrete"
    assert c.put(f"/api/plateformes/{pid}", json={**f, "stats": "https://pirate.test/"}).status_code == 422
    assert c.put(f"/api/plateformes/{pid}", json={**f, "stats": ""}).status_code == 200
    assert main.base.un("SELECT cle_stats FROM plateformes WHERE id=?", pid) == ""
    c.delete(f"/api/plateformes/{pid}")


def test_page_anti_robots_n_est_pas_une_panne(base, monkeypatch):
    vrai = httpx.AsyncClient
    page = httpx.MockTransport(lambda r: httpx.Response(403, headers={"x-vercel-mitigated": "challenge"}))
    monkeypatch.setattr(sondes, "client", lambda **kw: vrai(transport=page, **kw))
    monkeypatch.setattr(securite, "client", lambda **kw: vrai(transport=page, **kw))
    monkeypatch.setattr(securite, "_accepte_ancien_tls", lambda hote: False)
    r = asyncio.run(sondes.controler("https://x.test/", "attendu"))
    assert r["ok"] and r["code"] == 403 and "anti-robots" in r["detail"]
    for i in range(config.SEUILS["echecs_avant_alerte"]):
        base.ecrire("INSERT INTO mesures VALUES(?,?,?,?,?,?)", T - 60 * i, "zinafast:site", r["ok"], r["code"], r["ms"], r["detail"])
    ouvertes = passe(base)
    assert ouvertes["filtre:zinafast:site"]["gravite"] == "moyenne" and "panne:zinafast:site" not in ouvertes
    mesure(base, T + 60, 1)
    assert "filtre:zinafast:site" not in passe(base, T + 60)

    # L'audit ne note pas la page anti-robots : le dernier résultat connu reste, une seule fois signalé.
    ancien = [{"id": "entetes", "nom": "E", "ton": "moyenne", "court": "4 sur 6", "texte": "Manquants.", "corriger": ""}]
    audit = asyncio.run(securite.auditer({"site": {"url": "https://x.test/"}, "api": None, "preuve": True}))
    assert {c["id"]: c["ton"] for c in audit}["entetes"] == "inconnu"
    for _ in range(2):
        ancien = [c for c in securite.completer(audit, ancien) if c["id"] == "entetes"]
    assert ancien[0]["ton"] == "moyenne" and ancien[0]["texte"] == "Manquants. (dernier résultat connu)"


# ---------- Comptes ----------

@pytest.fixture
def sans_reseau(monkeypatch):
    async def ok(url, attendu=None):
        return {"ok": True, "code": 200, "ms": 5, "detail": ""}

    async def rien(*_):
        return None

    async def adresse(url):
        return url
    for objet, nom, f in ((sondes, "controler", ok), (main, "hygiene", rien), (plateformes, "normaliser", adresse)):
        monkeypatch.setattr(objet, nom, f)


def test_un_compte_ne_voit_ni_ne_touche_les_sites_des_autres(sans_reseau):
    a, b = client("awa@test.fr", "cinq-girafes-bleues"), client("ben@test.fr", "quatre-lampes-vertes")
    f = {"nom": "Secret Awa", "site": "https://awa.test/"}
    pid = a.post("/api/plateformes", json=f).json()["id"]
    main.base.ecrire("INSERT INTO alertes(cle,plateforme,gravite,titre,debut) VALUES('x',?,'haute','Secret Awa : panne',?)", pid, T)
    aid = main.base.un("SELECT id FROM alertes WHERE plateforme=?", pid)
    main.base.ecrire("INSERT INTO alertes(cle,plateforme,gravite,titre,debut,fin) VALUES('y',?,'haute','Secret Awa : finie',?,?)", pid, T, T)
    p = {"debut": T - 3600, "fin": T}
    for autre in (b, client()):                                                  # le responsable du service non plus
        for r in (autre.get(f"/api/plateformes/{pid}"), autre.get(f"/api/plateformes/{pid}/courbes", params=p),
                  autre.put(f"/api/plateformes/{pid}", json=f), autre.post(f"/api/plateformes/{pid}/preuve"), autre.delete(f"/api/plateformes/{pid}")):
            assert r.status_code == 404
        autre.post(f"/api/alertes/{aid}/acquitter")
        assert "awa" not in (autre.get("/api/etat").text + autre.get("/api/comparaison", params=p).text).lower()
    assert main.base.un("SELECT acquittee FROM alertes WHERE id=?", aid) == 0
    a.post(f"/api/alertes/{aid}/acquitter")
    assert main.base.un("SELECT acquittee FROM alertes WHERE id=?", aid) == 1
    d = a.get("/api/etat").json()
    assert [x["id"] for x in d["plateformes"]] == [pid] and len(d["alertes"]) == len(d["journal"]) == 1 and d["service"] is None

    assert a.post("/api/compte/supprimer", json={"mot_de_passe": "faux"}).status_code == 403
    assert a.post("/api/compte/supprimer", json={"mot_de_passe": "cinq-girafes-bleues"}).status_code == 200
    assert a.get("/api/etat").status_code == 401 and "awa" not in "\n".join(main.base.cx.iterdump()).lower()
    assert client().post("/api/compte/supprimer", json={"mot_de_passe": "mot-de-passe-de-test"}).status_code == 409


def test_toutes_les_routes_exigent_un_compte():
    """Une route ajoutée plus tard sans protection fait échouer ce test."""
    publiques = {"/sante", "/api/visite", "/api/acces", "/api/signal/{jeton}", "/api/signal/{jeton}/echec",
                 "/api/connexion", "/api/deconnexion", "/api/comptes", "/api/comptes/lien", "/api/comptes/lien/verifier", "/api/comptes/mot-de-passe"}
    vues, c = 0, TestClient(main.app)
    for route in main.app.routes:
        if route.path not in publiques:
            for methode in route.methods - {"HEAD"}:
                vues += 1
                assert c.request(methode, route.path.format(pid="zinafast", aid=1, ident="x")).status_code == 401, route.path
    assert vues >= 13


def test_nombre_de_sites_limite(sans_reseau, monkeypatch):
    monkeypatch.setattr(comptes, "SITES_MAX", 2)
    c = client("max@test.fr", "sept-cerises-rouges")
    codes = [c.post("/api/plateformes", json={"nom": "S", "site": "https://s.test/"}).status_code for _ in range(3)]
    assert codes == [201, 201, 403]


@pytest.mark.parametrize("email,mdp", [("pas-une-adresse", "cinq-girafes-bleues"), ("a@b.fr", "court"), ("a@b.fr", "aaaaaaaaaaaa"),
                                       ("a@b.fr", "motdepasse123"), ("a@b.fr,c@d.fr", "cinq-girafes-bleues")])
def test_inscription_refusee(email, mdp):
    assert TestClient(main.app).post("/api/comptes", json={"email": email, "mot_de_passe": mdp, "prenom": "A", "nom": "B"}).status_code == 422


def test_inscription_par_lien(monkeypatch):
    recus = []

    async def envoyer(sujet, texte, page, a):
        recus.append((a, texte))
        return ""
    monkeypatch.setattr(alertes, "envoyer", envoyer)
    monkeypatch.setattr(alertes, "email_configure", lambda: True)
    c = TestClient(main.app)
    assert c.post("/api/comptes", json={"email": "lea@test.fr", "mot_de_passe": "cinq-girafes-bleues", "prenom": "Léa", "nom": "B"}).status_code == 409   # adresse non prouvée
    r = [c.post("/api/comptes/lien", json={"email": e}) for e in ("Lea@test.fr", "admin@test.fr")]
    assert r[0].status_code == 200 and r[0].json() == r[1].json()                # ne dit pas qui a un compte
    a, texte = recus[0]
    jeton = re.search(r"#/lien/(\S+)", texte)[1]
    assert a == "lea@test.fr" and jeton not in "\n".join(main.base.cx.iterdump())
    url = "/api/comptes/mot-de-passe"
    verifier = "/api/comptes/lien/verifier"
    assert c.post(verifier, json={"jeton": jeton}).json() == {"email": "lea@test.fr", "nouveau": True}
    qui = {"jeton": jeton, "prenom": " Léa ", "nom": "Ouédraogo"}
    assert c.post(url, json={**qui, "mot_de_passe": "court"}).status_code == 422  # le lien reste valable
    assert c.post(url, json={"jeton": jeton, "mot_de_passe": "cinq-girafes-bleues"}).status_code == 422                       # nom demandé
    assert c.post(url, json={**qui, "mot_de_passe": "cinq-girafes-bleues"}).status_code == 200
    assert c.post(verifier, json={"jeton": jeton}).status_code == 410
    assert c.get("/api/etat").json()["compte"]["prenom"] == "Léa"
    assert c.put("/api/compte", json={"prenom": "Léa", "nom": " "}).status_code == 422
    c.put("/api/compte", json={"alertes": False})
    c.put("/api/compte", json={"prenom": "Léa", "nom": "Zongo"})
    assert (lambda x: (x["nom"], x["alertes"]))(c.get("/api/etat").json()["compte"]) == ("Zongo", False)
    assert c.get("/api/etat").json()["compte"]["verifie"] is True
    assert c.post(url, json={"jeton": jeton, "mot_de_passe": "six-girafes-bleues"}).status_code == 410                        # une seule fois
    assert c.post(url, json={"jeton": "faux", "mot_de_passe": "six-girafes-bleues"}).status_code == 410
    autre = client("lea@test.fr", "cinq-girafes-bleues")
    assert c.post("/api/compte/mot-de-passe", json={"actuel": "cinq-girafes-bleues", "nouveau": "huit-girafes-roses"}).status_code == 200
    assert c.get("/api/etat").status_code == 200 and autre.get("/api/etat").status_code == 401                                # autres sessions fermées
    perime = comptes.creer_lien(main.base, "lea@test.fr")
    main.base.ecrire("UPDATE liens SET expire=?", T - 1)
    assert c.post(url, json={"jeton": perime, "mot_de_passe": "six-girafes-bleues"}).status_code == 410
    monkeypatch.setattr(alertes, "email_configure", lambda: False)
    monkeypatch.setattr(config, "SUR_RAILWAY", True)
    assert c.get("/api/acces").json() == {"inscription": "fermee"}


def test_alertes_envoyees_a_chaque_proprietaire(base, monkeypatch):
    recus = []

    async def envoyer(sujet, texte, page, a):
        recus.append((a, texte))
        return ""
    monkeypatch.setattr(alertes, "envoyer", envoyer)
    monkeypatch.setattr(alertes, "email_configure", lambda: True)
    for i, (email, verifie, voulu) in enumerate((("lea@t.fr", 1, 1), ("non-confirme@t.fr", 0, 1), ("muet@t.fr", 1, 0))):
        cid = comptes.creer(base, email, "x", verifie)["id"]
        base.ecrire("UPDATE comptes SET alertes=? WHERE id=?", voulu, cid)
        base.ecrire("INSERT INTO plateformes(id,nom,site,proprietaire) VALUES(?,?,?,?)", f"s{i}", f"Site{i}", "https://s.test/", cid)
        mesure(base, T - 60, 0, cible=f"s{i}:site"); mesure(base, T, 0, cible=f"s{i}:site")
    mesure(base, T - 60, 0); mesure(base, T, 0)
    passe(base)
    asyncio.run(alertes.notifier(base, T))
    d = dict(recus)
    assert d.keys() == {"admin@test.fr", "lea@t.fr"}
    assert "Site0" in d["lea@t.fr"] and "ZinaFast" not in d["lea@t.fr"] and "Site0" not in d["admin@test.fr"]


def test_ancienne_base_rattachee_au_responsable(tmp_path):
    cx = sqlite3.connect(tmp_path / "v1.db")
    cx.execute("CREATE TABLE plateformes(id TEXT PRIMARY KEY, nom TEXT, site TEXT, attendu_site TEXT, api TEXT, attendu_api TEXT, jeton TEXT DEFAULT '')")
    cx.execute("INSERT INTO plateformes VALUES('a','A','https://a.test/','','','','')")
    cx.execute("CREATE TABLE comptes(id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE, mdp TEXT, cree INTEGER, verifie INTEGER, "
               "admin INTEGER, alertes INTEGER DEFAULT 1, envoi TEXT DEFAULT '')")      # comptes créés avant le prénom et le nom
    cx.commit(); cx.close()
    b = Base(tmp_path / "v1.db")
    for _ in range(2):                                                           # un redémarrage ne change rien
        comptes.amorcer(b)
    assert b.un("SELECT COUNT(*) FROM comptes") == 1 and plateformes.lister(b, 1)[0]["preuve"]
    assert comptes.identifier(b, "admin@test.fr", "mot-de-passe-de-test")["admin"]
    b.cx.close()


# ---------- Réseau et propriété ----------

def test_connexion_vers_un_reseau_interne_refusee(monkeypatch):
    """Couvre le domaine qui change d'adresse et la redirection : le contrôle se fait à la connexion."""
    for ip in ("127.0.0.1", "10.0.0.5", "169.254.169.254", "::1", "fd12::1"):
        monkeypatch.setattr(reseau.socket, "getaddrinfo", lambda *a, _ip=ip, **k: [(0, 0, 0, "", (_ip, 443))])
        r = asyncio.run(sondes.controler("https://piege.test/"))
        assert not r["ok"] and r["code"] == 0 and r["ms"] < 5000
        with pytest.raises(PermissionError):
            reseau.connecter("piege.test")

    async def essai():
        async with reseau.client() as c:
            await c.get("https://piege.test/")
    with pytest.raises(httpx.ConnectError, match="non publique"):
        asyncio.run(essai())


def test_audit_limite_sans_preuve(monkeypatch):
    chemins = []

    def repondre(q):
        chemins.append((q.url.host, q.url.path))
        return httpx.Response(200, text="<html>", json=None) if q.url.host != "dns.google" else httpx.Response(200, json={"Status": 3})
    r = audit(monkeypatch, repondre, preuve=False)
    assert set(r) == securite.POUR_TOUS and {c for h, c in chemins if h != "dns.google"} == {"/"}
    chemins.clear()
    audit(monkeypatch, repondre, api="https://victime.test/")                     # la preuve d'un site ne vaut pas pour un autre
    assert "victime.test" not in {h for h, _ in chemins}


def test_preuve_de_propriete(monkeypatch):
    p = {"proprietaire": 1, "site": {"url": "https://www.ex.test/"}, "api": None}
    code, pages, txt = plateformes.code_preuve(p), {}, []
    assert code != plateformes.code_preuve({**p, "proprietaire": 2})             # le code d'un autre compte ne sert à rien

    def repondre(q):
        if q.url.host == "dns.google":
            return httpx.Response(200, json={"Status": 0, "Answer": [{"type": 16, "data": f'"{t}"'} for t in txt]})
        return pages.get((q.url.host, q.url.path), httpx.Response(404))
    monkeypatch.setattr(securite, "client", lambda **kw: httpx.AsyncClient(transport=httpx.MockTransport(repondre), **kw))

    def prouve():
        return asyncio.run(securite.prouver(p))
    assert not prouve()
    balise = f'<META name="monitor-verification" content="{code}">'
    for cle, texte, attendu in ((("www.ex.test", "/monitor.txt"), code + "\n", True), (("www.ex.test", "/monitor.txt"), f"<p>{code}</p>", False),
                                (("www.ex.test", "/"), balise, True), (("www.ex.test", "/"), f"<p>{code}</p>", False)):
        pages.clear()
        pages[cle] = httpx.Response(200, text=texte)
        assert prouve() is attendu, texte
    pages.clear()
    pages.update({("www.ex.test", "/"): httpx.Response(302, headers={"location": "https://pirate.test/"}), ("pirate.test", "/"): httpx.Response(200, text=balise)})
    assert not prouve()
    txt.append(f"monitor-verification={code}")
    assert prouve()


def test_changer_de_domaine_annule_la_preuve(sans_reseau):
    c = client("zoe@test.fr", "neuf-tortues-lentes")
    pid = c.post("/api/plateformes", json={"nom": "Z", "site": "https://z.test/"}).json()["id"]
    assert c.get("/api/etat").json()["plateformes"][0]["code_preuve"].startswith("monitor-")
    main.base.ecrire("UPDATE plateformes SET preuve=1 WHERE id=?", pid)
    c.put(f"/api/plateformes/{pid}", json={"nom": "Z", "site": "https://www.z.test/accueil"})
    assert plateformes.trouver(main.base, pid)["preuve"]
    c.put(f"/api/plateformes/{pid}", json={"nom": "Z", "site": "https://victime.test/"})
    assert not plateformes.trouver(main.base, pid)["preuve"]


def test_visites_comptees_chez_tout_hebergeur():
    pid, ua = "discame", "Mozilla/5.0 (iPhone) Mobile"
    c = TestClient(main.app)
    origine = "https://" + plateformes.hote(plateformes.trouver(main.base, pid)["site"]["url"])

    def visite(page="/", venu="", site=pid, origine=origine, ua=ua):
        r = c.post("/api/visite", content=json.dumps({"s": site, "p": page, "r": venu}), headers={"Origin": origine, "User-Agent": ua})
        assert (r.status_code, r.content) == (204, b"")

    visite(venu="www.google.com")
    visite("/produits?email=a@b.fr", None)
    visite(ua="Mozilla/5.0 Windows")
    # Rien de ceci ne compte : autre site, robot, site inconnu, message abîmé ou énorme.
    visite(origine="https://pirate.example")
    visite(origine="https://faux" + origine[8:])
    visite(ua="Googlebot")
    visite(site="inconnu")
    for corps in (b"", b"[]", b"{}", b'{"s":1,"p":"/"}', b"x" * 5000):
        assert c.post("/api/visite", content=corps, headers={"Origin": origine, "User-Agent": ua}).status_code == 204
    admin = client()
    p = next(x for x in admin.get("/api/etat").json()["plateformes"] if x["id"] == pid)
    assert (p["visites"], p["visiteurs"], p["vues"], p["railway"]) == ("code", 2, 3, False)
    d = admin.get(f"/api/plateformes/{pid}").json()
    assert {x["chemin"]: x["n"] for x in d["pages"]} == {"/": 2, "/produits": 1}
    assert {x["nom"]: x["n"] for x in d["sources"]} == {"google.com": 1, "Accès direct": 1}
    assert {x["nom"]: x["n"] for x in d["appareils"]} == {"Téléphone ou tablette": 1, "Ordinateur": 1}
    assert "a@b.fr" not in "\n".join(main.base.cx.iterdump())


def test_visites_pas_comptees_deux_fois(base):
    visites.noter(base, ZF, "/", "", "1.1.1.1", "Mozilla/5.0")
    fin = T // 300 * 300 + 300
    railway.analyser(base, railway.Memoire(), ZF, [log(1), log(2, ip="9.9.9.9")], fin - 600, fin)
    assert base.un("SELECT COUNT(*) FROM visites") == 1 and base.un("SELECT SUM(n) FROM pages") == 1
    assert base.un("SELECT SUM(valeur) FROM series WHERE nom='2xx'") == 2  # le trafic, lui, reste mesuré


def test_visites_nombre_de_pages_limite(base, monkeypatch):
    monkeypatch.setattr(visites, "PAGES_MAX", 3)
    for i in range(6):
        visites.noter(base, ZF, f"/{i}", None, "1.1.1.1", "Mozilla/5.0")
    assert {r["chemin"]: r["n"] for r in base.lire("SELECT chemin,n FROM pages")} == {"/0": 1, "/1": 1, "/2": 1, "(autres pages)": 3}


# ---------- Cloudflare ----------

JOUR = datetime.now(UTC).strftime("%Y-%m-%d")


@pytest.fixture
def faux_cloudflare(monkeypatch):
    def repondre(r):
        cle = r.headers["authorization"].removeprefix("Bearer ")
        if cle == "mauvaise":
            return httpx.Response(400, json={"success": False, "errors": [{"code": 6003}]})
        if r.url.path.endswith("/zones"):
            return httpx.Response(200, json={"result": [{"id": "z-" + r.url.params["name"]}] if r.url.params["name"] in ("un.test", "deux.test") else []})
        if cle == "sans-stats":
            return httpx.Response(200, json={"data": None, "errors": [{"message": "not authorized"}]})
        return httpx.Response(200, json={"data": {"viewer": {"zones": [{"httpRequests1dGroups": [
            {"dimensions": {"date": JOUR}, "uniq": {"uniques": 42}, "sum": {"pageViews": 100, "threats": 3, "countryMap": [{"clientCountryName": "BF", "requests": 9}]}}]}]}}})
    monkeypatch.setattr(cloudflare, "client_api", lambda: httpx.AsyncClient(transport=httpx.MockTransport(repondre)))
    nuage = {"cf-ray": "1"}
    monkeypatch.setattr(cloudflare, "client", lambda **_: httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, headers=nuage))))
    return nuage


def test_visiteurs_par_cloudflare(sans_reseau, faux_cloudflare):
    c = client("cf@test.fr")
    un, deux, trois = (c.post("/api/plateformes", json={"nom": n, "site": f"https://www.{n}.test/"}).json()["id"] for n in ("un", "deux", "trois"))
    for pid, cle in ((un, "mauvaise"), (un, "sans-stats"), (trois, "bonne")):
        assert c.post(f"/api/plateformes/{pid}/cloudflare", json={"cle": cle}).status_code == 422
    assert not any(p["cloudflare"] for p in c.get("/api/etat").json()["plateformes"])
    assert c.post(f"/api/plateformes/{un}/cloudflare", json={"cle": " bonne "}).json() == {"sites": ["un", "deux"]}
    p = {x["id"]: x for x in c.get("/api/etat").json()["plateformes"]}
    # Une page vue en moins : le contrôle fait par Monitor à l'ajout.
    assert (p[un]["visites"], p[un]["visiteurs"], p[un]["vues"], p[deux]["cloudflare"], p[trois]["visites"]) == ("cloudflare", 42, 99, True, None)
    d = c.get(f"/api/plateformes/{un}").json()
    assert d["visiteurs"] == [{"jour": JOUR, "n": 42}] and d["pays"] == {"BF": 9} and d["menaces"] == [{"jour": JOUR, "n": 3}]
    assert "bonne" not in "\n".join(main.base.cx.iterdump()) and "bonne" not in c.get("/api/etat").text
    autre = client("autre-cf@test.fr")
    assert autre.post(f"/api/plateformes/{un}/cloudflare", json={"cle": "bonne"}).status_code == 404
    assert autre.delete(f"/api/plateformes/{un}/cloudflare").status_code == autre.get(f"/api/plateformes/{un}/domaine").status_code == 404
    assert c.delete(f"/api/plateformes/{un}/cloudflare").status_code == 200
    assert c.put(f"/api/plateformes/{deux}", json={"nom": "deux", "site": "https://neuf.test/"}).status_code == 200  # autre domaine : clé oubliée
    assert not any(p["cloudflare"] or p["visites"] for p in c.get("/api/etat").json()["plateformes"])


def test_cloudflare_ignore_sans_nuage_orange(sans_reseau, faux_cloudflare):
    c = client("nuage@test.fr")
    pid = c.post("/api/plateformes", json={"nom": "un", "site": "https://www.un.test/"}).json()["id"]

    def lire():
        asyncio.run(main.cycle_cloudflare())
        return c.get("/api/etat").json()["plateformes"][0], c.get(f"/api/plateformes/{pid}").json()
    faux_cloudflare.clear()
    c.post(f"/api/plateformes/{pid}/cloudflare", json={"cle": "bonne"})
    p, d = lire()
    assert (p["cloudflare"], p["proxy_cf"], p["visites"], p["visiteurs"], d["pays"], d["menaces"]) == (True, False, None, None, {}, [])
    faux_cloudflare["cf-ray"] = "1"
    p, d = lire()
    assert (p["proxy_cf"], p["visites"], p["visiteurs"], d["pays"]) == (True, "cloudflare", 42, {"BF": 9})
    assert lire()[0]["proxy_cf"] and main.base.etat(f"cloudflare:{pid}")["depuis"] == JOUR  # le passé du domaine n'est pas celui du site
    # L'hébergeur voit aussi le site : ses visiteurs priment, Cloudflare garde les pays et les menaces.
    main.base.ecrire("INSERT INTO visites VALUES(?,?,'x')", time.strftime("%Y-%m-%d"), pid)
    fiche = {**main.plateformes.trouver(main.base, pid), "jeton": True}
    assert main.origine_visites(fiche, None) == "hebergeur"


@pytest.mark.parametrize(("ns", "gere", "nom"), [
    ("jay.ns.cloudflare.com.", "cloudflare", ""), ("dns200.anycast.me.", "ailleurs", "OVH"), ("ns1.inconnu.test.", "ailleurs", "")])
def test_ou_est_gere_le_domaine(monkeypatch, ns, gere, nom):
    def repondre(r):
        if r.url.host != "dns.google":
            return httpx.Response(200, headers={"cf-ray": "1"} if gere == "cloudflare" else {})
        demande = r.url.params["name"]
        return httpx.Response(200, json={"Answer": [{"name": demande + ".", "type": 2, "data": ns}]} if demande == "x.co.test" else {})
    monkeypatch.setattr(cloudflare, "client", lambda **_: httpx.AsyncClient(transport=httpx.MockTransport(repondre)))
    d = asyncio.run(cloudflare.domaine("https://boutique.x.co.test/"))
    assert (d["gere"], d["nom"], d["domaine"], d["proxy"]) == (gere, nom, "x.co.test", gere == "cloudflare")


# ---------- Pages importantes, tâches, date du domaine ----------

def test_page_importante_en_panne(base):
    page = suivis.ajouter_page(base, "zinafast", "Connexion", "https://www.zinafast.com/login", "")
    c = suivis.cible(page)
    for i in range(3):
        mesure(base, T - 60 * i, 0, cible=c)
        mesure(base, T - 60 * i, 1)
    o = passe(base)
    assert o[f"panne:{c}"]["gravite"] == "haute" and "Connexion" in o[f"panne:{c}"]["titre"] and "panne:zinafast:site" not in o
    mesure(base, T + 60, 1, cible=c)
    assert f"panne:{c}" not in passe(base, T + 60)
    # Tout le site tombe : une seule alerte, celle du site.
    for i in range(2, 5):
        mesure(base, T + 60 * i, 0, cible=c)
        mesure(base, T + 60 * i, 0)
    o = passe(base, T + 240)
    assert "panne:zinafast:site" in o and f"panne:{c}" not in o
    suivis.retirer_page(base, "zinafast", page["id"])
    assert not suivis.pages(base) and not base.un("SELECT COUNT(*) FROM mesures WHERE cible=?", c)


def test_tache_silencieuse_ou_en_echec(base):
    ident = suivis.ajouter_tache(base, "zinafast", "Sauvegarde", "jour")
    cle, jeton = f"tache:{ident}", suivis.taches(base)[0]["jeton"]
    assert cle not in passe(base, T + 90 * 86400)            # jamais branchée : pas d'alerte
    suivis.signaler(base, jeton, True)
    t = suivis.taches(base)[0]["dernier"]
    assert cle not in passe(base, t + 26 * 3600)             # retard toléré
    assert "signe de vie" in passe(base, t + 28 * 3600)[cle]["titre"]
    suivis.signaler(base, jeton, True)
    assert cle not in passe(base, t + 60)
    suivis.signaler(base, jeton, False)
    assert "a échoué" in passe(base, t + 60)[cle]["titre"]
    suivis.retirer_tache(base, "zinafast", ident)
    assert cle not in passe(base, t + 90)


def test_date_du_domaine_saisie(base):
    p = plateformes.trouver(base, "sirago")
    assert "sirago-admin" in plateformes.trouver(base, "sirago-admin")["id"]
    assert suivis.poser_echeance(base, p, (date.today() + timedelta(days=20)).isoformat()) == ["SiraGo", "SiraGo Admin"]
    o = passe(base)
    assert o["domaine:sirago"]["gravite"] == "moyenne" and "20 j" in o["domaine:sirago-admin"]["titre"] and "domaine:zinafast" not in o
    base.poser("domaine:sirago", 300)                         # la date trouvée automatiquement l'emporte
    assert plateformes.jours_domaine(base, plateformes.trouver(base, "sirago")) == 300
    base.ecrire("UPDATE plateformes SET echeance=? WHERE id='sirago-admin'", (date.today() - timedelta(days=2)).isoformat())
    assert "expiré" in passe(base)["domaine:sirago-admin"]["titre"]
    for mauvaise in ("2020-01-01", "demain", "2090-01-01"):
        with pytest.raises(ValueError):
            suivis.lire_echeance(mauvaise)


def test_suivis_par_l_api(sans_reseau, monkeypatch):
    a, b = client("sua@test.fr", "cinq-girafes-bleues"), client("sub@test.fr", "quatre-lampes-vertes")
    pid = a.post("/api/plateformes", json={"nom": "Boutique", "site": "https://sua.test/accueil"}).json()["id"]
    u, page, tache = f"/api/plateformes/{pid}", {"nom": "Panier", "adresse": "/panier"}, {"nom": "Copie", "frequence": "jour"}
    ident = a.post(u + "/pages", json=page).json()["id"]
    assert a.post(u + "/pages", json=page).status_code == 422                    # déjà suivie
    tid = a.post(u + "/taches", json=tache).json()["id"]
    assert a.post(u + "/taches", json={"nom": "x", "frequence": "siècle"}).status_code == 422
    for r in (b.post(u + "/pages", json=page), b.delete(f"{u}/pages/{ident}"), b.post(u + "/taches", json=tache),
              b.delete(f"{u}/taches/{tid}"), b.put(u + "/echeance", json={"date": ""})):
        assert r.status_code == 404
    def lire():
        return a.get("/api/etat").json()["plateformes"][0]
    p = lire()
    assert p["pages"][0]["url"] == "https://sua.test/panier" and p["pages"][0]["dernier"]["ok"] and p["taches"][0]["etat"] == "attente"
    public = TestClient(main.app)
    jeton = p["taches"][0]["jeton"]
    assert public.get("/api/signal/inconnu").json() == public.get(f"/api/signal/{jeton}").json() and lire()["taches"][0]["etat"] == "ok"
    public.post(f"/api/signal/{jeton}/echec")
    assert lire()["taches"][0]["etat"] == "echec"
    assert a.put(u + "/echeance", json={"date": "2001-01-01"}).status_code == 422

    async def casse(url, attendu=None):
        return {"ok": False, "code": 404, "ms": 5, "detail": "page introuvable (code 404)"}
    monkeypatch.setattr(sondes, "controler", casse)
    autre = {"nom": "Vieux", "adresse": "/vieux"}
    assert a.post(u + "/pages", json=autre).status_code == 409 and a.post(u + "/pages", json={**autre, "forcer": True}).status_code == 201
    a.delete(u)
    assert "sua.test" not in "\n".join(main.base.cx.iterdump())


# ---------- Rapports et prospects ----------

def test_rapport(base):
    p = plateformes.trouver(base, "zinafast")
    vide = rapport.construire(base, plateformes.trouver(base, "sirago"), T)
    assert vide["debut"] is None and vide["en_ligne"] is None and vide["attaques"] is None    # rien mesuré : ne rien inventer
    for i in range(8):
        mesure(base, T - 60 * i, i > 1, ms=400)
    for debut, fin in ((T - 900, T - 300), (T - 50 * 86400, T - 49 * 86400)):
        base.ecrire("INSERT INTO alertes(cle,plateforme,gravite,titre,detail,debut,fin) "
                    "VALUES('panne:zinafast:site','zinafast','critique','x','y',?,?)", debut, fin)
    base.ecrire("INSERT INTO series VALUES(?,'zinafast','','attaque_scan',12)", T - 60)
    r = rapport.construire(base, p, T)
    assert r["en_ligne"] == 75 and r["vitesse"] == 400 and r["verifications"] == 8 and r["debut"] == T - 420
    assert len(r["pannes"]) == r["signales"] == r["regles"] == 1 and r["attaques"] == 12


def test_prospect_jamais_fouille_sans_accord(sans_reseau):
    c = client()
    f = {"nom": "Prospect", "site": "https://prospect.test/"}
    pid = c.post("/api/plateformes", json=f).json()["id"]
    preuve = lambda: plateformes.trouver(main.base, pid)["preuve"]  # noqa: E731
    assert not preuve()                                              # même ajouté par le responsable du service
    c.put(f"/api/plateformes/{pid}", json={**f, "autorise": True})
    assert preuve()
    c.put(f"/api/plateformes/{pid}", json=f)
    assert not preuve()
    u = client("tri@test.fr", "cinq-girafes-bleues")
    autre = u.post("/api/plateformes", json={**f, "autorise": True}).json()["id"]
    assert not plateformes.trouver(main.base, autre)["preuve"]       # case réservée au responsable
    u.put("/api/compte", json={"entreprise": " Tri  Web ", "contact": "70 00 00 00"})
    assert u.get("/api/etat").json()["compte"]["entreprise"] == "Tri Web"
    assert u.get(f"/api/plateformes/{pid}/rapport").status_code == 404
    c.delete(f"/api/plateformes/{pid}")


def test_photo_de_profil(sans_reseau):
    a, b = client("photo-a@test.fr", "cinq-girafes-bleues"), client("photo-b@test.fr", "cinq-girafes-bleues")
    image = b"\xff\xd8\xff" + b"x" * 500
    version = lambda c: c.get("/api/etat").json()["compte"]["photo"]  # noqa: E731
    assert version(a) is None
    assert a.get("/api/compte/photo").status_code == 404
    assert a.put("/api/compte/photo", content=image).status_code == 200
    r = a.get("/api/compte/photo")
    assert r.content == image and r.headers["content-type"] == "image/jpeg" and r.headers["x-content-type-options"] == "nosniff"
    assert b.get("/api/compte/photo").status_code == 404              # chacun ne voit que la sienne
    premiere = version(a)
    a.put("/api/compte/photo", content=image)
    assert version(a) != premiere                                     # nouvelle adresse, donc pas d'ancienne photo gardée
    assert a.put("/api/compte/photo", content=b"<svg onload=alert(1)>").status_code == 415
    assert a.put("/api/compte/photo", content=image + b"x" * main.PHOTO_MAX).status_code == 413
    assert a.delete("/api/compte/photo").status_code == 200 and version(a) is None
    a.put("/api/compte/photo", content=image)
    a.post("/api/compte/supprimer", json={"mot_de_passe": "cinq-girafes-bleues"})
    assert main.base.un("SELECT COUNT(*) FROM photos") == 0
    assert a.get("/api/compte/photo").status_code == 401


def test_verifier_maintenant(sans_reseau, monkeypatch):
    c, base, t = client(), main.base, int(time.time())
    base.ecrire("DELETE FROM mesures WHERE cible='zinafast:site'")
    for i in (90, 30):
        mesure(base, t - i, 0)
    assert "panne:zinafast:site" in passe(base, t)
    verifier = lambda cle, pid="zinafast": c.post(f"/api/plateformes/{pid}/verifier", json={"cle": cle})  # noqa: E731
    r = verifier("panne:zinafast:site")
    assert r.json() == {"etat": "regle", "texte": "Réponse en 5 ms."}
    assert not base.lire("SELECT 1 FROM alertes WHERE cle='panne:zinafast:site' AND fin IS NULL")
    assert verifier("panne:discame:site").status_code == 404  # adresse d'un autre site

    controle = lambda i, ton: {"id": i, "nom": i, **securite.resultat(ton, "", "")}  # noqa: E731
    base.poser("controles:zinafast", [controle("entetes", "moyenne"), controle("cors", "moyenne")])
    base.ecrire("UPDATE etats SET ts=5 WHERE cle='controles:zinafast'")
    audits = []

    async def auditer(p, evites, seul):
        audits.append(seul)
        return [controle(seul, "ok")]
    monkeypatch.setattr(securite, "auditer", auditer)
    assert verifier("securite:entetes:zinafast").json() == {"etat": "en_cours", "fini": True}
    assert [x["ton"] for x in base.etat("controles:zinafast")] == ["ok", "moyenne"]  # seul le point demandé est refait
    assert base.un("SELECT ts FROM etats WHERE cle='controles:zinafast'") == 5  # l'audit complet garde son rythme
    codes = [verifier("securite:entetes:zinafast").status_code for _ in range(10)]
    assert codes == [200] * 9 + [429] and set(audits) == {"entetes"}
    with main.seul("audit:zinafast"):
        assert verifier("securite:entetes:zinafast").status_code == 409

    autre = client("verif@test.fr", "cinq-girafes-bleues")
    assert autre.post("/api/plateformes/zinafast/verifier", json={"cle": "panne:zinafast:site"}).status_code == 404


def test_un_seul_audit_a_la_fois():
    with main.seul("x") as a, main.seul("x") as b:
        assert a and not b
    with main.seul("x") as encore:
        assert encore


def test_chaque_probleme_a_son_guide():
    """Une alerte ou un contrôle ajouté plus tard sans guide fait échouer ce test."""
    racine = Path(__file__).parents[2]
    lire = lambda f: (racine / f).read_text(encoding="utf-8")  # noqa: E731
    cles = lambda f: set(re.findall(r"^  \"?([\w-]+)\"?: \{$", lire(f), re.M))  # noqa: E731
    guides, attaques = cles("frontend/public/js/guides.js"), cles("frontend/public/js/attaques.js")
    code = lire("backend/app/alertes.py")
    alertes_connues = set(re.findall(r'(?:yield |cle = |, )f"(\w+):\{', code)) - {"securite", "stats", "mesure"} | {"cpu", "memoire", "disque"}
    controles = {i for i, *_ in securite.CONTROLES} | {"certificat", "domaine", "django"}
    assert len(alertes_connues) >= 18
    assert not (alertes_connues | controles) - guides
    assert len(attaques) >= 30
    liens = set(re.findall(r'"([\w-]+)"', " ".join(re.findall(r"voir: \[(.*?)\]", lire("frontend/public/js/guides.js")))))
    assert liens and not liens - attaques


def test_verifier_un_site_toujours_en_panne(sans_reseau, monkeypatch):
    internet = True

    async def panne(url, attendu=None):
        return {"ok": False, "code": 503, "ms": 5, "detail": "réponse HTTP 503"}

    async def internet_ok():
        return internet
    monkeypatch.setattr(sondes, "controler_avec_reprise", panne)
    monkeypatch.setattr(sondes, "internet_ok", internet_ok)
    c, t = client(), int(time.time())
    main.base.ecrire("DELETE FROM mesures WHERE cible='zinafast:site'")
    mesure(main.base, t - 30, 0)
    verifier = lambda: c.post("/api/plateformes/zinafast/verifier", json={"cle": "panne:zinafast:site"})  # noqa: E731
    assert verifier().json() == {"etat": "reste", "texte": "réponse HTTP 503"}
    avant = main.base.un("SELECT COUNT(*) FROM mesures")
    internet = False  # panne de Monitor, pas du site : rien n'est enregistré contre lui
    assert verifier().status_code == 503
    assert main.base.un("SELECT COUNT(*) FROM mesures") == avant


def test_analyse_demandes():
    lignes = [("site", log(i, f"/commandes/{i}?code=secret", age=100, )) for i in range(8)]
    lignes += [("site", log(20, "/lent", 500, age=50)), ("site", log(21, "/.env", 404)), ("site", log(22, "/", ua="Monitor/1.0")), ("site", log(23, "/x", age=9000))]
    for i, (_, x) in enumerate(lignes):
        x["totalDuration"] = 100 * (i + 1)
    r = analyse.resumer_demandes(lignes, T - 3600, T)
    assert r["bilan"]["n"] == 9 and r["bilan"]["erreur"] == 1 and r["robots"] == 1  # ni nos contrôles, ni les robots, ni l'hors-période
    assert {(p["page"], p["n"]) for p in r["pages"]} == {("/commandes/…", 8), ("/lent", 1)}
    assert sum(t["n"] for t in r["tranches"]) == 9 and r["lentes"][0]["page"] == "/lent" and r["erreurs"][0]["code"] == 500
    assert "secret" not in json.dumps(r) and "1.1.1.1" not in json.dumps(r)         # ni paramètres d'adresse, ni adresse IP


def test_analyse_messages():
    def msg(texte, severite="error", age=60):
        return {"timestamp": datetime.fromtimestamp(T - age, UTC).isoformat(), "message": texte, "severity": severite, "tags": {"serviceId": "s"}}
    r = analyse.resumer_messages([
        msg("2026-01-01 LOG:  checkpoint complete"), msg("INFO démarré"), msg("a.py:1: UnorderedObjectListWarning: x"), msg("Not Found: /a"),
        msg("ValueError: commande 12 refusée", age=59.95), msg("    at payer (a.js:3)", age=59.9), msg("ValueError: commande 98 refusée", age=30),
        msg("connexion postgres://admin:motsecret@hote password=abc123 Authorization: Bearer abcdefghijkl", "info")], {"s": "api"}, T - 3600, T)
    assert r["total"] == {"erreur": 2, "attention": 1, "info": 4}                    # stderr n'est pas toujours une erreur
    assert (r["groupes"][0]["n"], r["groupes"][0]["texte"]) == (2, "ValueError: commande 98 refusée")
    assert not any(x in json.dumps(r) for x in ("motsecret", "abc123", "abcdefghijkl"))
    assert r["lignes"][0]["ts"] > r["lignes"][-1]["ts"] and any("refusée\n    at payer" in x["texte"] for x in r["lignes"])  # détail recollé


def test_analyse_versions_et_filtre(base, monkeypatch):
    def v(i, service, age, statut="SUCCESS", commit="abcdef123"):
        return {"id": i, "status": statut, "createdAt": datetime.fromtimestamp(T - age, UTC).isoformat(),
                "service": {"id": service, "name": service}, "meta": {"commitHash": commit, "commitMessage": "Titre\ndétail", "branch": "main"}}
    for ts, ms in ((T - 9000, 200), (T - 6000, 900)):
        base.ecrire("INSERT INTO series VALUES(?,?,?,?,?)", ts, "zinafast", "", "p95", ms)
    g = analyse.regrouper_versions([v("1", "api", 7200), v("2", "site", 7210), v("0", "api", 90000, "REMOVED", "999")], [{"latestDeployment": {"id": "1"}}], base, "zinafast")
    assert [len(x["services"]) for x in g] == [2, 1] and g[0]["titre"] == "Titre" and g[0]["effet"]["p95"] == [200, 900]
    assert g[0]["services"][0]["statut"] == "Version actuelle"

    vus = []

    async def faux(c, jeton, requete, **a):
        if requete is railway.Q_JETON:
            return {"projectToken": {"projectId": "p", "environmentId": "e"}}
        if requete is railway.Q_ENV:
            return {"environment": {"serviceInstances": {"edges": [{"node": {"serviceId": "s", "serviceName": "api", "domains": {"customDomains": [{"domain": "x"}]}}}]}}}
        if requete is analyse.Q_VERSIONS:
            return {"deployments": {"edges": [{"node": v("n", "s", 600)}, {"node": v("a", "s", 90000, "REMOVED")}, {"node": v("vieux", "s", 990000, "REMOVED")}]}}
        vus.append(a)
        return {"httpLogs": [], "environmentLogs": []}
    monkeypatch.setattr(railway, "_appel", faux)
    asyncio.run(analyse.messages("j", 1, "", "api", 'a" OR @level:info "b'))
    assert vus.pop()["f"] == '"a  OR @level:info  b" @service:s'                      # la saisie reste une simple phrase
    asyncio.run(analyse.demandes("j", 24))
    assert [a["d"] for a in vus] == ["n", "a"]                                       # versions successives de la période, pas les plus vieilles


def test_analyse_reservee_au_proprietaire():
    pid = "zinafast"
    main.base.ecrire("UPDATE plateformes SET jeton='' WHERE id=?", pid)
    for vue in ("demandes", "messages", "versions", "reseau"):
        assert client("curieux@test.fr", "un-mot-de-passe-long").get(f"/api/plateformes/{pid}/{vue}").status_code == 404
        assert client().get(f"/api/plateformes/{pid}/{vue}").status_code == 409
    assert client().get(f"/api/plateformes/{pid}/demandes?heures=9999").status_code == 422


def test_messages_expliques():
    def msg(texte, age):
        return {"timestamp": datetime.fromtimestamp(T - age, UTC).isoformat(), "message": texte, "severity": "error", "tags": {"serviceId": "s"}}
    r = analyse.resumer_messages([
        msg('Error: Failed to find Server Action "x". This request might be from an older or newer deployment.', 90),
        msg('Error: Failed to find Server Action "y". This request might be from an older or newer deployment.', 80), msg("    at r$ (/app/a.js:1)", 79.9),
        msg('Error: Failed to find Server Action "7f3a9c0d11". This request', 70), msg("FATAL: sorry, too many clients already", 60),
        msg("TypeError: x is undefined", 50), msg("LOG:  checkpoint starting: time", 40)], {"s": "site"}, T - 3600, T)
    assert r["total"] == {"erreur": 2, "attention": 0, "info": 4}
    g = {x["clair"]["titre"]: x for x in r["groupes"]}
    assert g["Un robot a testé une faille connue"]["n"] == 2 and "Une page n'était plus à jour" in g
    assert r["groupes"][0]["niveau"] == "erreur" and not any("enregistre" in t for t in g)      # la vie normale du serveur n'est pas un problème
    assert all(x["clair"]["faire"] and "at r$" not in x["clair"]["sens"] for x in r["groupes"])
    assert len({i for i, *_ in explications.REGLES}) == len(explications.REGLES)


def lien(dst, port, src=40000, sens="egress", proto="tcp", service="s"):
    return {"direction": sens, "l4Protocol": proto, "srcAddr": "10.0.0.1", "dstAddr": dst, "srcPort": src, "dstPort": port, "byteCount": 10, "serviceId": service}


def test_reseau_connexions_suspectes():
    noms = {"s": "site"}
    normal = [lien("8.8.8.8", 0, 0, proto="icmp")] * 50 + [lien(f"9.9.{i}.1", 443) for i in range(200)]
    normal += [lien(f"9.9.{i}.1", 50000, 8080) for i in range(200)] + [lien("fd12::1", 23)] * 9 + [lien("ff02::1:3", 5355, 60000, proto="udp")] * 9
    assert flux.suspects(normal, [{"serviceId": "s", "qname": "api.stripe.com"}], noms) == []    # tests de connexion, sites, réponses, réseau privé
    genres = lambda f, n=(): [x["genre"] for x in flux.suspects(f, n, noms)]  # noqa: E731
    assert genres([lien("9.9.9.9", 23)] * 3) == ["port"]
    assert genres([lien(f"9.9.9.{i}", 25) for i in range(6)]) == ["email"]
    assert genres([lien(f"9.9.9.{i}", 22) for i in range(40)]) == ["balayage"]
    assert genres([], [{"serviceId": "s", "qname": "pool.supportxmr.com"}]) == ["minage"]


def test_alertes_reseau(base):
    def serie(nom, ts, v):
        base.ecrire("INSERT INTO series VALUES(?,?,?,?,?)", ts, "zinafast", "", nom, v)
    for h in range(8, 100):
        serie("envoye", T - h * 3600, 20)
        serie("trafic", T - h * 3600, 100)
    serie("envoye", T - 400, 250)
    base.poser("flux:zinafast", {"ts": T, "portes": [{"service": "pg", "port": 5432, "base": "PostgreSQL"}, {"service": "x", "port": 7000, "base": ""}],
                                 "suspects": [{"service": "site", "genre": "minage", "detail": "site contacte pool"}]})
    o = passe(base)
    assert o["sortant:zinafast"]["gravite"] == "critique" and "pg (PostgreSQL)" in o["base_ouverte:zinafast"]["detail"]
    assert "sortie:zinafast" in o and "afflux:zinafast" not in o
    serie("trafic", T - 300, 4000)                                        # 20 000 demandes : les visites expliquent les données envoyées
    base.poser("flux:zinafast", {"ts": T - 5000, "portes": [], "suspects": []})
    o = passe(base)
    assert "afflux:zinafast" in o and "sortie:zinafast" not in o
    assert "sortant:zinafast" in o                                        # lecture trop ancienne : on ne ferme rien
    base.ecrire("DELETE FROM series WHERE ts<?", T - 86400)
    assert "afflux:zinafast" not in passe(base)                           # moins de deux jours d'historique


def test_reseau_releve_et_vue(base, monkeypatch):
    maintenant = int(time.time())
    quart = maintenant // 300 * 300

    async def faux(c, jeton, requete, **v):
        if requete is railway.Q_JETON:
            return {"projectToken": {"projectId": "p", "environmentId": "e"}}
        if requete is railway.Q_ENV:
            return {"environment": {"serviceInstances": {"edges": [{"node": {"serviceId": "s", "serviceName": "site ", "domains": {"customDomains": [{"domain": "x"}]}}}]}}}
        if requete is flux.Q_FLUX:
            lignes = [(lien("9.9.9.9", 443, src), quart - 700, "internet") for src in (40001, 40002)] + [(lien("9.9.9.8", 23), quart - 700, "internet")]
            lignes += [(lien("fd12::1", 5432), quart - 700, "service")]
            debut, fin = railway.horodatage(v["b"]), railway.horodatage(v["a"])
            return {"networkFlowLogs": [{**x, "byteCount": 1_000_000, "peerKind": genre, "captureEnd": datetime.fromtimestamp(ts, UTC).isoformat()}
                                        for x, ts, genre in lignes if debut <= ts <= fin]}
        if requete is flux.Q_NOMS:
            return {"dnsQueryLogs": [{"qname": "api.exemple.com", "answers": ["9.9.9.9"], "serviceId": "s"}]}
        return {"s0": [{"applicationPort": 5432, "proxyPort": 1, "domain": "d", "deletedAt": None}, {"applicationPort": 6379, "deletedAt": "2026"}]}
    monkeypatch.setattr(railway, "_appel", faux)
    asyncio.run(flux.relever(base, "zinafast", "j"))
    asyncio.run(flux.relever(base, "zinafast", "j"))
    assert [r["valeur"] for r in base.lire("SELECT valeur FROM series WHERE nom='envoye'")] == [3]   # ni doublon, ni échange interne
    assert [x["base"] for x in base.etat("flux:zinafast")["portes"]] == ["PostgreSQL"]
    v = asyncio.run(flux.vue(base, "zinafast", "j", 1))
    assert v["services"][0]["envoye"] == 3 and round(sum(t["envoye"] for t in v["tranches"]), 6) == 3
    assert {(c["nom"], c["n"], c["suspect"]) for c in v["contacts"]} == {("api.exemple.com", 2, False), ("", 1, True)}


def test_reseau_lecture_incomplete(monkeypatch):
    """Pendant une attaque, il y a trop de connexions pour tout lire : le volume est estimé, pas sous-évalué."""
    async def faux(c, jeton, requete, **v):
        fin = railway.horodatage(v["a"])
        return {"networkFlowLogs": [{**lien("9.9.9.9", 443, i + 1000), "byteCount": 1_000_000, "peerKind": "edge_proxy",
                                     "captureEnd": datetime.fromtimestamp(fin - i, UTC).isoformat()} for i in range(v["n"])]}
    monkeypatch.setattr(railway, "_appel", faux)
    monkeypatch.setattr(flux, "LIGNES", 26)
    debut = T // 300 * 300 - 300
    lignes, complet = asyncio.run(flux.lire(None, "j", "e", debut, debut + 300))
    assert complet == debut + 200
    v = flux.volumes(lignes, {"s": "site"}, debut, debut + 300, complet)
    assert list(v) == [(debut + 300, "site", "envoye")] and 280 < v[debut + 300, "site", "envoye"] < 330


# ---------- Analyste de triage des attaques ----------

def _mem(pid, evenements):
    m = railway.Memoire()
    m.evenements[pid] = [(int(time.time()), *e) for e in evenements]
    return m


def test_triage_scan_benin(base):
    # Toutes les adresses sensibles répondent « introuvable » : rien obtenu, aucun fichier exposé.
    base.poser("controles:zinafast", [{"id": "fichiers", "nom": "Fichiers privés", "ton": "ok", "court": "Protégés",
                                       "texte": "", "corriger": "", "technique": ""}])
    mem = _mem("zinafast", [("scan", "6.6.6.6", "/.env", 404), ("scan", "6.6.6.6", "/.git/config", 404)])
    t = analyste.trier(base, mem, ZF, "scan:zinafast")
    assert t["categorie"] == "benin" and t["gravite"] == "info" and t["preuves"]["ip"] == "6.6.6.6"


def test_triage_scan_soft_200(base):
    # Le robot reçoit des 200, mais l'audit confirme qu'aucun fichier n'est exposé : c'est le shell HTML.
    base.poser("controles:zinafast", [{"id": "fichiers", "nom": "Fichiers privés", "ton": "ok", "court": "Protégés",
                                       "texte": "", "corriger": "", "technique": ""}])
    mem = _mem("zinafast", [("scan", "5.5.5.5", "/.env", 200), ("scan", "5.5.5.5", "/service-account.json", 200)])
    t = analyste.trier(base, mem, ZF, "scan:zinafast")
    assert t["categorie"] == "soft" and t["gravite"] == "info" and "404" in t["action"]


def test_triage_scan_danger(base):
    # L'audit signale une vraie fuite de fichiers : un robot qui sonde devient critique.
    base.poser("controles:zinafast", [{"id": "fichiers", "nom": "Fichiers privés", "ton": "critique", "court": "Accessibles",
                                       "texte": "", "corriger": "", "technique": ""}])
    mem = _mem("zinafast", [("scan", "6.6.6.6", "/.env", 200)])
    t = analyste.trier(base, mem, ZF, "scan:zinafast")
    assert t["categorie"] == "danger" and t["gravite"] == "critique"


def test_triage_connexion_bourrage(base):
    seuil_ip = config.SEUILS["echecs_connexion_ip"]
    evs = [("connexion", "7.7.7.7", "/api/auth/login", 401) for _ in range(seuil_ip)]
    t = analyste.trier(base, _mem("zinafast", evs), ZF, "connexions:zinafast")
    assert t["categorie"] == "bourrage" and t["gravite"] == "haute" and t["preuves"]["n"] == seuil_ip


def test_triage_hors_perimetre(base):
    assert analyste.trier(base, railway.Memoire(), ZF, "panne:zinafast:site") is None


def test_triage_silence_scan_benin_bout_en_bout(base):
    # Un scan sans succès devient « info » : ni e-mail ni pastille rouge, mais visible avec son verdict.
    evs = [("scan", "6.6.6.6", f"/.env{i}", 404) for i in range(config.SEUILS["scans_ip"] + 1)]
    a = passe(base, T, _mem("zinafast", evs))["scan:zinafast"]
    assert a["gravite"] == "info" and a["a_envoyer"] == ""
    assert json.loads(a["analyse"])["categorie"] == "benin"


# ---------- Narration par Claude (couche facultative) ----------

def test_narration_sans_cle_ne_fait_rien(base, monkeypatch):
    # Sans clé API, aucune requête réseau : narrer rend None et disponible() est faux.
    monkeypatch.setattr(analyste, "env", lambda k, *a: "")
    assert analyste.disponible() is False
    assert asyncio.run(analyste.narrer({"titre": "t", "explication": "e"})) is None


def test_enrichir_pose_le_recit_de_claude(base, monkeypatch):
    # Avec une clé, enrichir demande la narration à Claude et la range dans l'analyse de l'alerte.
    monkeypatch.setattr(analyste, "env", lambda k, *a: "clé-test")

    async def faux(verdict):
        return "En clair : un robot a essayé, sans succès."
    monkeypatch.setattr(analyste, "narrer", faux)

    evs = [("scan", "6.6.6.6", f"/.env{i}", 404) for i in range(config.SEUILS["scans_ip"] + 1)]
    passe(base, T, _mem("zinafast", evs))
    asyncio.run(analyste.enrichir(base))
    a = base.lire("SELECT analyse FROM alertes WHERE cle='scan:zinafast' AND fin IS NULL")[0]
    assert json.loads(a["analyse"])["recit"] == "En clair : un robot a essayé, sans succès."


def test_enrichir_ne_retente_pas_une_narration_echouee(base, monkeypatch):
    # narrer a déjà échoué (recit=None présent) : on ne rappelle pas Claude.
    monkeypatch.setattr(analyste, "env", lambda k, *a: "clé-test")
    appels = []

    async def faux(verdict):
        appels.append(1)
        return None
    monkeypatch.setattr(analyste, "narrer", faux)

    evs = [("scan", "6.6.6.6", f"/.env{i}", 404) for i in range(config.SEUILS["scans_ip"] + 1)]
    passe(base, T, _mem("zinafast", evs))
    asyncio.run(analyste.enrichir(base))
    asyncio.run(analyste.enrichir(base))          # deuxième cycle : la tentative est déjà marquée
    assert len(appels) == 1
