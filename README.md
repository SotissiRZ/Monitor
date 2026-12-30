# Monitor

Surveille des sites web et prévient par e-mail. Chacun crée son compte et ajoute ses sites. Besoins et seuils : [cahier des charges](ZSR-TechNum_Monitoring_Center.md).

```text
backend/    Python (FastAPI) : contrôles, alertes, API, SQLite
  plateformes.yml     sites du premier démarrage et seuils d'alerte
  app/comptes.py      comptes, sessions, liens par e-mail
  app/reseau.py       connexions sortantes : jamais vers un réseau interne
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
Copy-Item backend/.env.example backend/.env   # puis renseigner MOT_DE_PASSE et COMPTE_ADMIN
docker compose up -d --build
```

Ouvrir <http://localhost:8080> et se connecter avec l'adresse `COMPTE_ADMIN` et `MOT_DE_PASSE`. Ne pas laisser tourner une copie locale avec les mêmes jetons d'alerte que la production : chaque message arriverait en double.

## Mettre en ligne sur Railway

1. Pousser ce dépôt sur GitHub (privé), puis créer un projet Railway.
2. **Service `backend`** : Root Directory `/backend`. Ajouter un volume monté sur `/data`. Variables : celles de `backend/.env.example`, plus `PORT=8000`. Ne pas générer de domaine.
3. **Service `frontend`** : Root Directory `/frontend`. Variable `BACKEND_URL=http://${{backend.RAILWAY_PRIVATE_DOMAIN}}:8000`. Générer un domaine.
4. Renseigner `ADRESSE_PUBLIQUE` avec ce domaine sur le backend, puis ouvrir le site et suivre « Administration du service » dans « Réglages ».

Garder **une seule instance** du backend : deux enverraient les alertes en double.

| À brancher | Comment |
|---|---|
| E-mail (Brevo) | Valider l'expéditeur dans Brevo, créer une clé API (`xkeysib-…`, pas la clé SMTP), remplir `BREVO_API_KEY` et `ALERTE_EMAIL_DE`, relancer, puis « Envoyer un essai » dans « Réglages » |
| Signe de vie | healthchecks.io : période 1 min, délai de grâce 5 min, copier l'URL de ping |
| Utilisateurs | Installer le connecteur sur chaque site : [connecteurs/django](connecteurs/django/README.md) |
| Visiteurs, sans toucher au site | Onglet « Visiteurs » du site : connecter Cloudflare avec une clé en lecture seule. Les étapes s'adaptent si le domaine est géré ailleurs |
| Rapport d'une page (PDF) | Bouton « Rapport » du site : bilan pour un prospect ou suivi pour un client, au nom de votre entreprise |
| Pages importantes | Onglet « Pages et tâches » du site : un nom et une adresse (`/connexion` suffit), 10 au maximum |
| Sauvegardes et tâches automatiques | Même onglet : ajouter la tâche, puis ouvrir son adresse secrète à chaque réussite (`… && curl -fsS -m 10 --retry 3 <adresse>`), ou `<adresse>/echec`. Demande un Monitor en ligne |
| Date d'un domaine introuvable (`.bf`) | Même onglet |
| Visiteurs, autre solution | Coller sur le site la ligne donnée par son onglet « Visiteurs ». Demande un Monitor en ligne, avec `ADRESSE_PUBLIQUE` |
| En plus, si le site est chez Railway : ressources, erreurs et attaques | Dans chaque projet Railway : Settings > Tokens, environnement production. Le saisir dans « Modifier », sur la page du site |

## Comptes

- **Responsable** : créé au premier démarrage à partir de `COMPTE_ADMIN`. Il reçoit les sites déjà surveillés. Il ne voit pas les sites des autres.
- **Inscription** : par un lien envoyé par e-mail. Sans Brevo, elle est directe sur un PC et fermée en ligne, faute de pouvoir vérifier l'adresse.
- **`MOT_DE_PASSE` chiffre aussi les clés Railway.** Changer le mot de passe du compte dans l'interface ne le modifie pas. Le garder.
- **Preuve de propriété** : la recherche de failles ne se fait que sur un site dont le compte a publié le code (balise, fichier `monitor.txt` ou enregistrement TXT). Les sites du responsable en sont dispensés.
- Toute nouvelle route doit exiger un compte et passer par `mien()` : deux tests échouent sinon.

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
