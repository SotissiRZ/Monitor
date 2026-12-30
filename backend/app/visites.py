"""Visites mesurées par le petit code collé sur un site (`/m.js`), quel que soit son hébergeur.

Ni cookie, ni adresse IP enregistrée : une empreinte valable un seul jour sert à ne pas compter deux fois la même personne.
"""
import hashlib
import json
import re
import secrets
import time
from urllib.parse import urlsplit

ROBOT = re.compile(r"bot|crawl|spider|slurp|curl|wget|python|httpx|go-http|scan|monitor|preview|headless|facebookexternalhit|node|axios|undici|okhttp", re.I)
MOBILE = re.compile(r"mobi|android|iphone|ipad", re.I)
HOTE = re.compile(r"[a-z0-9.-]{1,80}", re.I)
PAGES_MAX = 1000  # adresses différentes gardées par site et par jour : le code est public, n'importe qui peut en inventer


def hote(url):
    return urlsplit(url).hostname.removeprefix("www.")


def empreinte(base, pid, ip, ua, jour, aujourdhui):
    sel = base.etat("sel")
    if not sel or sel["jour"] != aujourdhui:  # sel jeté chaque jour : une empreinte ne permet pas de suivre quelqu'un
        sel = {"jour": aujourdhui, "sel": secrets.token_hex(16)}
        base.poser("sel", sel)
    return hashlib.sha256(f"{sel['sel']}|{jour}|{pid}|{ip}|{ua}".encode()).hexdigest()[:16]


def active(base, pid, t=None):
    """Le code a compté une visite dans les 7 derniers jours."""
    m = base.etat(f"mesure:{pid}")
    return bool(m and (t or time.time()) - m["vu"] < 7 * 86400)


def lire(corps):
    """Page et provenance envoyées par le navigateur, ou None si le message n'a pas la bonne forme."""
    try:
        d = json.loads(corps)
        pid, page, venu = d["s"], d["p"], d.get("r")
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if not isinstance(pid, str) or not isinstance(page, str) or not page.startswith("/"):
        return None
    if venu is not None and not (isinstance(venu, str) and (venu == "" or HOTE.fullmatch(venu))):
        venu = None
    return pid, page.split("?")[0].split("#")[0][:120], venu


def du_site(p, origine):
    """Le navigateur dit d'où part la visite : seules celles du site lui-même comptent."""
    try:
        source = (urlsplit(origine).hostname or "").removeprefix("www.")
    except ValueError:
        return False
    return source == hote(p["site"]["url"]) or source.endswith("." + hote(p["site"]["url"]))


def noter(base, p, page, venu, ip, ua):
    if not ua or ROBOT.search(ua):
        return
    pid, t = p["id"], int(time.time())
    jour = time.strftime("%Y-%m-%d", time.localtime(t))
    e = empreinte(base, pid, ip, ua, jour, jour)
    with base.transaction():
        nouveau = not base.un("SELECT 1 FROM visites WHERE jour=? AND plateforme=? AND empreinte=?", jour, pid, e)
        base.ecrire("INSERT OR IGNORE INTO visites VALUES(?,?,?)", jour, pid, e)
        connue = base.un("SELECT 1 FROM pages WHERE jour=? AND plateforme=? AND chemin=?", jour, pid, page)
        if not connue and base.un("SELECT COUNT(*) FROM pages WHERE jour=? AND plateforme=?", jour, pid) >= PAGES_MAX:
            page = "(autres pages)"
        base.ecrire("INSERT INTO pages VALUES(?,?,?,1) ON CONFLICT DO UPDATE SET n=n+1", jour, pid, page)
        reperes = [("appareil", "Téléphone ou tablette" if MOBILE.search(ua) else "Ordinateur")] if nouveau else []
        if venu is not None:  # None : passage d'une page à l'autre du site
            nom = venu.lower().removeprefix("www.") or "Accès direct"
            if base.un("SELECT COUNT(*) FROM provenances WHERE jour=? AND plateforme=? AND genre='source'", jour, pid) >= PAGES_MAX:
                nom = "Autres"
            reperes.append(("source", nom))
        for genre, nom in reperes:
            base.ecrire("INSERT INTO provenances VALUES(?,?,?,?,1) ON CONFLICT DO UPDATE SET n=n+1", jour, pid, genre, nom)
        base.poser(f"mesure:{pid}", {"vu": t})
