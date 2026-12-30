# Monitor

Surveillance des plateformes ZSR-TechNum. Besoins et seuils : [cahier des charges](ZSR-TechNum_Monitoring_Center.md).

```text
backend/    Python (FastAPI) : contrôles, alertes, API, SQLite
  plateformes.yml     sites du premier démarrage et seuils d'alerte
  app/plateformes.py  sites gérés depuis l'interface
  app/sondes.py     contrôles externes      app/railway.py   collecte Railway
  app/alertes.py    règles et envois        app/main.py      boucles et API
  app/courbes.py    agrégation des séries temporelles
frontend/   Interface sans étape de compilation, servie par Caddy, qui relaie /api vers le backend
  public/js/courbes.js   explorateur de courbes
  public/vendor/         uPlot 1.6.32 (licence MIT), copié tel quel
```

## Essayer sur le PC

```powershell
Copy-Item backend/.env.example backend/.env   # puis renseigner MOT_DE_PASSE
docker compose up -d --build
```

Ouvrir <http://localhost:8080>. Ne pas laisser tourner une copie locale avec les mêmes jetons d'alerte que la production : chaque message arriverait en double.

## Mettre en ligne sur Railway

1. Pousser ce dépôt sur GitHub (privé), puis créer un projet Railway.
2. **Service `backend`** : Root Directory `/backend`. Ajouter un volume monté sur `/data`. Variables : celles de `backend/.env.example`, plus `PORT=8000`. Ne pas générer de domaine.
3. **Service `frontend`** : Root Directory `/frontend`. Variable `BACKEND_URL=http://${{backend.RAILWAY_PRIVATE_DOMAIN}}:8000`. Générer un domaine.
4. Ouvrir le domaine et suivre les connexions à brancher dans « Réglages ».

Garder **une seule instance** du backend : deux enverraient les alertes en double.

| À brancher | Comment |
|---|---|
| E-mail (Brevo) | Valider l'expéditeur dans Brevo, créer une clé API (`xkeysib-…`, pas la clé SMTP), remplir `BREVO_API_KEY`, `ALERTE_EMAIL_DE` et `ALERTE_EMAIL_A`, relancer, puis « Tester les alertes » dans « Réglages » |
| Signe de vie | healthchecks.io : période 1 min, délai de grâce 5 min, copier l'URL de ping |
| Utilisateurs | Installer le connecteur sur chaque site : [connecteurs/django](connecteurs/django/README.md) |
| Trafic et ressources (Railway) | Dans chaque projet Railway : Settings > Tokens, environnement production. Le saisir dans « Modifier », sur la page du site |

## Développer

```powershell
cd backend
python -m venv .venv
.venv/Scripts/pip install -r requirements-dev.txt
.venv/Scripts/ruff check .
.venv/Scripts/pytest
```

Les mêmes vérifications tournent sur GitHub à chaque envoi. Dans l'interface, tout texte passe par `el()` (`frontend/public/js/dom.js`), jamais par `innerHTML` : les journaux contiennent des chemins écrits par des attaquants.

L'interface n'a pas d'étape de compilation. `js/app.js` gère le menu et la navigation, `js/pages/` contient un fichier par page et `js/composants.js` les éléments communs. La police Geist (`polices/`, licence OFL) et uPlot (`vendor/`, licence MIT) sont inclus dans le dépôt.
