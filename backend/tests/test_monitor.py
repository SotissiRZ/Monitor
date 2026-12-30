import asyncio
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, UTC

os.environ.update(MOT_DE_PASSE="mot-de-passe-de-test")
import tempfile
os.environ["DONNEES"] = tempfile.mkdtemp()

import httpx
import pytest
from fastapi.testclient import TestClient

from app import alertes, config, courbes, main, plateformes, railway, securite, sondes, stats
from app.base import Base

ZF = next(p for p in config.PLATEFORMES_INITIALES if p["id"] == "zinafast")
T = int(time.time())


@pytest.fixture
def base():
    b = Base(":memory:")
    plateformes.amorcer(b)
    b.ecrire("UPDATE plateformes SET jeton=? WHERE id='zinafast'", plateformes.chiffrer("x"))
    return b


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

    async def faux(sujet, texte):
        envois.append(texte)
        return reponses.pop(0)
    monkeypatch.setattr(alertes, "envoyer", faux)
    monkeypatch.setattr(alertes, "email_configure", lambda: True)
    for _ in range(3):
        asyncio.run(alertes.notifier(base, T))
    assert base.etat("envoi") == ""
    assert len(envois) == 2 and "CRITIQUE" in envois[0] and "À faire" not in envois[0] and "➡️" in envois[0]


def test_acces():
    c = TestClient(main.app)  # sans « with » : la surveillance ne démarre pas
    assert c.get("/sante").status_code == 200
    assert c.post("/api/plateformes", json={"nom": "x", "site": "https://x.com"}).status_code == 401
    assert c.delete("/api/plateformes/zinafast").status_code == 401
    for url in ("/api/etat", "/api/plateformes/zinafast"):
        assert c.get(url).status_code == 401
    assert c.post("/api/test-alerte").status_code == 401
    assert c.get("/api/etat", headers={"Cookie": "session=99999999999.faux"}).status_code == 401
    assert c.post("/api/connexion", json={"mot_de_passe": "non"}).status_code == 403
    assert c.post("/api/connexion", json={"mot_de_passe": "mot-de-passe-de-test"}).status_code == 200
    assert len(c.get("/api/etat").json()["plateformes"]) == len(config.PLATEFORMES_INITIALES)
    assert c.get("/api/plateformes/zinafast?heures=168").status_code == 200
    assert c.get("/api/plateformes/inconnue").status_code == 404
    assert c.post("/api/test-alerte").status_code == 409
    for _ in range(12):
        r = c.post("/api/connexion", json={"mot_de_passe": "non"})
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
    main.essais.clear()
    c = TestClient(main.app)
    c.post("/api/connexion", json={"mot_de_passe": "mot-de-passe-de-test"})
    fiche = {"nom": "Éduca Pro", "site": "https://educa.test/", "jeton": "secret-railway"}
    assert c.post("/api/plateformes", json=fiche).status_code == 409             # injoignable : on prévient
    assert c.post("/api/plateformes", json={**fiche, "forcer": True}).json() == {"id": "educa-pro"}
    assert c.post("/api/plateformes", json={**fiche, "forcer": True}).json() == {"id": "educa-pro-2"}
    assert "secret-railway" not in c.get("/api/etat").text and "secret-railway" not in "\n".join(main.base.cx.iterdump())
    assert plateformes.jeton(main.base, "educa-pro") == "secret-railway"
    resultat.update(ok=True, detail="")
    assert c.put("/api/plateformes/educa-pro", json={"nom": "Educa", "site": "https://educa.test/"}).status_code == 200
    p = plateformes.trouver(main.base, "educa-pro")
    assert p["nom"] == "Educa" and p["jeton"]                                    # jeton vide : conservé
    c.put("/api/plateformes/educa-pro", json={"nom": "Educa", "site": "https://educa.test/", "retirer_jeton": True})
    assert not plateformes.trouver(main.base, "educa-pro")["jeton"]
    for pid in ("educa-pro", "educa-pro-2"):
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
    main.essais.clear()
    c = TestClient(main.app)
    url = "/api/plateformes/zinafast/courbes"
    assert c.get(url, params={"debut": T - 3600, "fin": T}).status_code == 401
    c.post("/api/connexion", json={"mot_de_passe": "mot-de-passe-de-test"})
    assert c.get(url, params={"debut": T - 3600, "fin": T}).json()["graphes"][0]["id"] == "reponse"
    assert c.get(url, params={"debut": T - 10, "fin": T}).status_code == 422
    assert c.get("/api/plateformes/inconnue/courbes", params={"debut": T - 3600, "fin": T}).status_code == 404


def test_envoi_brevo(monkeypatch):
    for nom, v in (("BREVO_API_KEY", "xkeysib-test"), ("ALERTE_EMAIL_DE", "alertes@zsr.test"), ("ALERTE_EMAIL_A", "a@zsr.test, b@zsr.test,")):
        monkeypatch.setenv(nom, v)
    recues, reponse = [], httpx.Response(201, json={"messageId": "1"})
    vrai = httpx.AsyncClient

    def repondre(requete):
        recues.append(requete)
        return reponse
    monkeypatch.setattr(alertes.httpx, "AsyncClient", lambda **kw: vrai(transport=httpx.MockTransport(repondre), **kw))
    assert alertes.email_configure() and asyncio.run(alertes.envoyer("Sujet", "<b>chemin</b>")) == ""
    corps = json.loads(recues[0].content)
    assert recues[0].headers["api-key"] == "xkeysib-test" and str(recues[0].url) == "https://api.brevo.com/v3/smtp/email"
    assert corps["to"] == [{"email": "a@zsr.test"}, {"email": "b@zsr.test"}] and "<b>" not in corps["htmlContent"]
    reponse = httpx.Response(401, json={"message": "Key not found"})
    erreur = asyncio.run(alertes.envoyer("Sujet", "x"))
    assert "Key not found" in erreur and "xkeysib" not in erreur


def test_comparaison_et_barres(base):
    for pid in ("discame", "zinafast"):
        for i in range(5):
            mesure(base, T - i * 60, 1, 200, f"{pid}:site")
    g = courbes.comparer(base, T - 3600, T)["graphes"][0]
    assert {s["nom"]: (s["stats"] or {}).get("moy") for s in g["series"]} == {"Ticket Roogo": None, "Discame": 200, "ZinaFast": 200, "SiraGo": None}
    main.essais.clear()
    c = TestClient(main.app)
    assert c.get("/api/comparaison", params={"debut": T - 3600, "fin": T}).status_code == 401
    c.post("/api/connexion", json={"mot_de_passe": "mot-de-passe-de-test"})
    assert c.get("/api/comparaison", params={"debut": T - 3600, "fin": T}).status_code == 200
    cible = c.get("/api/etat").json()["plateformes"][0]["cibles"][0]
    assert len(cible["barre"]) == 24 and len(c.get("/api/plateformes/zinafast").json()["jours"]["site"]) == 30


# ---------- Audit de sécurité ----------

def audit(monkeypatch, repondre):
    """Lance l'audit contre un faux site ; `repondre(requête)` rend une réponse httpx."""
    monkeypatch.setattr(securite, "client", lambda **kw: httpx.AsyncClient(transport=httpx.MockTransport(repondre), follow_redirects=kw["follow_redirects"]))
    monkeypatch.setattr(securite, "_accepte_ancien_tls", lambda hote: hote.startswith("api."))
    p = {"site": {"url": "https://www.ex.test/"}, "api": {"url": "https://api.ex.test/sante"}}
    return {c["id"]: c for c in asyncio.run(securite.auditer(p))}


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
        if "inexistante" in chemin:
            return httpx.Response(404, text="DEBUG = True")
        if chemin in ("/", "/sante"):
            return httpx.Response(200, text='<script src="/app.js"></script>', headers={
                "access-control-allow-origin": q.headers.get("origin", ""), "access-control-allow-credentials": "true", "server": "nginx/1.18"})
        return httpx.Response(404)
    r = audit(monkeypatch, repondre)
    assert {i for i, c in r.items() if c["ton"] == "critique"} == {"fichiers", "cles", "debug"}
    assert {i for i, c in r.items() if c["ton"] == "haute"} == {"https", "cors"}
    assert {i for i, c in r.items() if c["ton"] == "moyenne"} == set(r) - {"fichiers", "cles", "debug", "https", "cors"}
    assert cle not in json.dumps(r) and "abc" not in json.dumps(r)               # jamais la valeur du secret
    assert all(c["corriger"] for c in r.values())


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
    main.essais.clear()
    c = TestClient(main.app)
    c.post("/api/connexion", json={"mot_de_passe": "mot-de-passe-de-test"})
    f = {"nom": "Boutik", "site": "https://b.test/", "stats": "https://b.test/s/"}
    assert c.post("/api/plateformes", json=f).status_code == 422
    assert c.post("/api/plateformes", json={**f, "cle_stats": "cle-tres-secrete"}).status_code == 201
    assert "cle-tres-secrete" not in c.get("/api/etat").text and plateformes.cle_stats(main.base, "boutik") == "cle-tres-secrete"
    assert c.put("/api/plateformes/boutik", json=f).status_code == 200           # même adresse : clé conservée
    assert plateformes.cle_stats(main.base, "boutik") == "cle-tres-secrete"
    assert c.put("/api/plateformes/boutik", json={**f, "stats": "https://pirate.test/"}).status_code == 422
    assert c.put("/api/plateformes/boutik", json={**f, "stats": ""}).status_code == 200
    assert main.base.un("SELECT cle_stats FROM plateformes WHERE id='boutik'") == ""
    c.delete("/api/plateformes/boutik")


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
    audit = asyncio.run(securite.auditer({"site": {"url": "https://x.test/"}, "api": None}))
    assert {c["id"]: c["ton"] for c in audit}["entetes"] == "inconnu"
    for _ in range(2):
        ancien = [c for c in securite.completer(audit, ancien) if c["id"] == "entetes"]
    assert ancien[0]["ton"] == "moyenne" and ancien[0]["texte"] == "Manquants. (dernier résultat connu)"
