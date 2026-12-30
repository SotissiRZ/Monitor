"""Utilisateurs et activité, fournis par le connecteur installé sur chaque site (voir connecteurs/)."""
import time

import httpx
from pydantic import BaseModel, Field, ValidationError

from .reseau import client
from .reseau import lire as lire_page


class ErreurStats(Exception):
    pass


class Periodes(BaseModel):
    h24: int = Field(0, ge=0)
    j7: int = Field(0, ge=0)
    j30: int = Field(0, ge=0)


class Jour(BaseModel):
    jour: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    n: int = Field(ge=0)


class Utilisateurs(BaseModel):
    total: int = Field(ge=0)
    inscrits: Periodes | None = None
    connectes: Periodes | None = None
    par_jour: list[Jour] = Field([], max_length=40)


class Activite(BaseModel):
    nom: str = Field(max_length=40)
    h24: int | None = None  # absent si le modèle n'a pas de date de création
    j7: int | None = None
    j30: int | None = None
    total: int = Field(ge=0)


class Paiements(BaseModel):
    dernier: int = Field(ge=0)               # date du dernier paiement réussi
    silence: int = Field(ge=0)               # secondes écoulées depuis, au moment du relevé
    clients_sans_succes: int = Field(ge=0)   # clients distincts ayant essayé depuis
    essais: int = Field(ge=0)                # sur les 28 jours avant ce dernier paiement
    reussis: int = Field(ge=0)
    semaines: list[int] = Field(min_length=4, max_length=4)  # réussites aux mêmes heures, 4 semaines passées
    h24: int = Field(0, ge=0)
    j7: int = Field(0, ge=0)
    j30: int = Field(0, ge=0)


class Releve(BaseModel):
    """Tout champ inattendu est ignoré : une donnée personnelle envoyée par erreur ne sera pas stockée."""
    utilisateurs: Utilisateurs
    activite: list[Activite] = Field([], max_length=12)
    paiements: Paiements | None = None
    administrateurs: int | None = Field(None, ge=0)
    django: str = Field("", max_length=20, pattern=r"^[\w.]*$")


async def lire(url, cle):
    try:
        async with client(follow_redirects=False) as c:
            r, corps = await lire_page(c, url, 200_000, headers={"Authorization": f"Bearer {cle}"})
    except httpx.HTTPError as e:
        raise ErreurStats(f"adresse injoignable ({type(e).__name__})") from None
    if r.status_code == 404:
        raise ErreurStats("adresse introuvable ou clé refusée (404) : vérifier MONITOR_CLE sur le site")
    if r.status_code != 200:
        raise ErreurStats(f"le site répond par une erreur (code {r.status_code})")
    try:
        return Releve.model_validate_json(corps).model_dump()
    except ValidationError:
        raise ErreurStats("réponse dans un format inattendu") from None


def enregistrer(base, pid, releve):
    ts, u = int(time.time()), releve["utilisateurs"]
    base.poser(f"stats:{pid}", releve)
    for nom, v in (("utilisateurs", u["total"]), ("inscrits", (u["inscrits"] or {}).get("h24")), ("connectes", (u["connectes"] or {}).get("h24"))):
        if v is not None:
            base.ecrire("INSERT INTO series VALUES(?,?,?,?,?)", ts, pid, "", nom, v)
