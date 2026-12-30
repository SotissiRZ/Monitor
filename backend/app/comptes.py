"""Comptes, sessions et liens envoyés par e-mail. Seules les empreintes des jetons sont enregistrées."""
import hashlib
import hmac
import re
import secrets
import time
from collections import defaultdict, deque

from .config import env

SESSION = 30 * 86400
LIEN = 2 * 3600
LONGUEUR = 10
SITES_MAX = 10
FACILES = ("password", "motdepasse", "azerty", "qwerty", "123456", "monitor", "abcdef")
_essais = defaultdict(deque)


def _hacher(mdp, sel):
    return hashlib.scrypt(mdp.encode(), salt=sel, n=2**15, r=8, p=1, maxmem=2**26)


def chiffrer(mdp):
    sel = secrets.token_bytes(16)
    return f"{sel.hex()}:{_hacher(mdp, sel).hex()}"


_LEURRE = chiffrer(secrets.token_hex(16))


def _verifier(mdp, enregistre):
    sel, attendu = enregistre.split(":")
    return hmac.compare_digest(_hacher(mdp, bytes.fromhex(sel)).hex(), attendu)


def empreinte(jeton):
    return hashlib.sha256(jeton.encode()).hexdigest()


def trop(cle, maximum, secondes):
    """Compte un essai. Vrai si la limite est dépassée."""
    t = time.time()
    if len(_essais) > 20000:  # les clés viennent de l'extérieur : ne pas laisser grossir sans fin
        for k in [k for k, v in _essais.items() if not v or t - v[-1] > 3600]:
            del _essais[k]
    q = _essais[cle]
    while q and t - q[0] > secondes:
        q.popleft()
    if len(q) >= maximum:
        return True
    q.append(t)
    return False


def adresse(texte):
    email = texte.strip().lower()
    if len(email) > 200 or not re.fullmatch(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\".]{2,}", email):
        raise ValueError("Cette adresse e-mail ne semble pas correcte.")
    return email


def mot_de_passe(mdp, email=""):
    if len(mdp) < LONGUEUR:
        raise ValueError(f"Choisissez un mot de passe d'au moins {LONGUEUR} caractères.")
    if len(mdp) > 200:
        raise ValueError("Ce mot de passe est trop long.")
    simple = mdp.lower()
    if len(set(simple)) < 5 or simple.startswith(FACILES) or simple in (email, email.split("@")[0]):
        raise ValueError("Ce mot de passe est trop facile à deviner. Essayez plusieurs mots à la suite.")
    return mdp


def identite(prenom, nom):
    propres = [" ".join(x.split()) for x in (prenom, nom)]
    if not all(propres):
        raise ValueError("Indiquez votre prénom et votre nom.")
    if any(len(x) > 60 or not x.isprintable() for x in propres):
        raise ValueError("Ce prénom ou ce nom ne semble pas correct.")
    return propres


def par_email(base, email):
    return next(iter(base.lire("SELECT * FROM comptes WHERE email=?", email)), None)


def par_id(base, cid):
    return next(iter(base.lire("SELECT * FROM comptes WHERE id=?", cid)), None)


def creer(base, email, mdp, verifie, admin=False, prenom="", nom=""):
    base.ecrire("INSERT INTO comptes(email,mdp,cree,verifie,admin,prenom,nom) VALUES(?,?,?,?,?,?,?)",
                email, chiffrer(mdp), int(time.time()), verifie, admin, prenom, nom)
    return par_email(base, email)


def identifier(base, email, mdp):
    """Le compte si le mot de passe est bon. Même durée de calcul si l'adresse est inconnue."""
    compte = par_email(base, email)
    return compte if _verifier(mdp, compte["mdp"] if compte else _LEURRE) and compte else None


def changer(base, compte, mdp):
    base.ecrire("UPDATE comptes SET mdp=? WHERE id=?", chiffrer(mdp), compte["id"])
    base.ecrire("DELETE FROM sessions WHERE compte=?", compte["id"])  # toute autre session est fermée


def ouvrir(base, compte):
    jeton = secrets.token_urlsafe(32)
    base.ecrire("INSERT INTO sessions VALUES(?,?,?)", empreinte(jeton), compte["id"], int(time.time()) + SESSION)
    return jeton


def lire_session(base, jeton):
    r = base.lire("SELECT c.* FROM sessions s JOIN comptes c ON c.id=s.compte WHERE s.empreinte=? AND s.expire>?", empreinte(jeton), int(time.time()))
    return r[0] if r else None


def fermer(base, jeton):
    base.ecrire("DELETE FROM sessions WHERE empreinte=?", empreinte(jeton))


def creer_lien(base, email):
    jeton = secrets.token_urlsafe(32)
    base.ecrire("INSERT INTO liens VALUES(?,?,?)", empreinte(jeton), email, int(time.time()) + LIEN)
    return jeton


def lire_lien(base, jeton):
    return base.un("SELECT email FROM liens WHERE empreinte=? AND expire>?", empreinte(jeton), int(time.time()))


def utiliser_lien(base, jeton, mdp, prenom="", nom=""):
    """Recevoir le lien prouve que l'adresse est la bonne : il crée le compte ou change son mot de passe."""
    with base.transaction():
        email = lire_lien(base, jeton)
        if not email:
            return None
        base.ecrire("DELETE FROM liens WHERE email=?", email)
        compte = par_email(base, email)
        if not compte:
            return creer(base, email, mdp, True, prenom=prenom, nom=nom)
        changer(base, compte, mdp)
        base.ecrire("UPDATE comptes SET verifie=1 WHERE id=?", compte["id"])
        return par_id(base, compte["id"])


def supprimer(base, cid):
    email = base.un("SELECT email FROM comptes WHERE id=?", cid)
    base.ecrire("DELETE FROM liens WHERE email=?", email)
    base.ecrire("DELETE FROM sessions WHERE compte=?", cid)
    base.ecrire("DELETE FROM photos WHERE compte=?", cid)
    base.ecrire("DELETE FROM comptes WHERE id=?", cid)


def amorcer(base):
    """Premier démarrage avec des comptes : le responsable reçoit les sites déjà surveillés et garde son mot de passe."""
    admin = base.un("SELECT id FROM comptes WHERE admin=1")
    if admin is None:
        try:
            email = adresse(env("COMPTE_ADMIN"))
        except ValueError:
            raise SystemExit("COMPTE_ADMIN absent ou incorrect : indiquez l'adresse e-mail du responsable (voir .env.example).") from None
        admin = creer(base, email, env("MOT_DE_PASSE"), True, True)["id"]
    base.ecrire("UPDATE plateformes SET proprietaire=?, preuve=1 WHERE proprietaire IS NULL", admin)
