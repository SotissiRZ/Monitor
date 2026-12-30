# Connecteur Django

Donne à Monitor le nombre d'utilisateurs, d'inscriptions, de connexions et l'activité du site. Seuls des nombres sortent du site, jamais de données personnelles.

1. Copier `monitor_stats.py` à côté de `settings` (voir le tableau).
2. Dans `urls.py` :
   ```python
   from config.monitor_stats import monitor_stats
   path("api/monitor/stats/", monitor_stats),
   ```
3. Dans les réglages, choisir l'activité à compter :

| Site | Dossier | `MONITOR_ACTIVITE` |
|---|---|---|
| Ticket Roogo | `backend/billetix/` | `{"Commandes": "orders.Order", "Événements": "events.Event"}` |
| Discame | `backend/config/` | `{"Messages reçus": "inbox.ContactMessage", "Paiements": "billing.Payment"}` |
| ZinaFast | `backend/config/` | `{"Rendez-vous": "appointments.Appointment", "Commandes": "orders.Order", "Salons": "salons.Salon"}` |
| SiraGo | `backend/config/` | `{"Courses": "rides.Ride", "Chauffeurs": "drivers.DriverProfile"}` |

   Pour être prévenu quand les paiements s'arrêtent, ajouter `MONITOR_PAIEMENTS`. Exemple de Ticket Roogo :
   ```python
   MONITOR_PAIEMENTS = {
       "modele": "payments.Payment", "date": "initiated_at", "statut": "status", "reussis": ["succeeded", "refunded"],
       "client": "order__buyer", "exclure": {"gateway": "simulation"},
   }
   ```
   `date` est la date de l'essai de paiement. `exclure` est facultatif. Aucun montant n'est transmis.

4. Créer une clé avec `python -c "import secrets; print(secrets.token_urlsafe(32))"` et l'ajouter au service backend du site sous le nom `MONITOR_CLE`. Une clé différente par site.
5. Déployer, puis dans Monitor : « Modifier » le site, Options avancées, saisir l'adresse `https://api.…/api/monitor/stats/` et la clé.

Les personnes connectées sont comptées d'après les sessions SimpleJWT (`token_blacklist`), sinon d'après `last_login`. La commande `flushexpiredtokens` efface les anciennes sessions : les chiffres sur 30 jours sont alors incomplets.
