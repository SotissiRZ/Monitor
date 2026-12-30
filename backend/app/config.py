import os
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parent.parent
_brut = yaml.safe_load((RACINE / "plateformes.yml").read_text(encoding="utf-8"))

PLATEFORMES_INITIALES = _brut["plateformes"]
SEUILS = _brut["seuils"]
AGENT = "Monitor/1.0"
SUR_RAILWAY = bool(os.getenv("RAILWAY_ENVIRONMENT_NAME"))
VOLUME = os.getenv("RAILWAY_VOLUME_MOUNT_PATH", "")
DONNEES = Path(os.getenv("DONNEES") or VOLUME or RACINE / "donnees")
RETENTION_JOURS = 90
ADRESSE_PUBLIQUE = (os.getenv("ADRESSE_PUBLIQUE", "").strip() or ("" if SUR_RAILWAY else "http://localhost:8080")).rstrip("/")


def env(nom):
    return os.getenv(nom, "").strip()
