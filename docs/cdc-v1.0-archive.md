# ZSR-TechNum Monitoring Center

## Architecture et guide de déploiement

**Objectif :** construire un centre de supervision centralisé pour
surveiller les plateformes ZSR-TechNum, leurs visiteurs, leur
disponibilité, leurs performances et les événements de sécurité.

**Plateformes ciblées :** - Ticket Roogo ---
`https://ticket-roogo.com` - Discame --- domaine de production à
confirmer - ZinaFast --- `https://zinafast.com` - Autres plateformes à
ajouter ultérieurement

**Environnement de départ :** - Windows avec PowerShell - Docker Desktop
installé - SSD externe de 1 To, identifié par `E:` - Hébergement des
plateformes : environnement mixte (Railway, Vercel et autres) -
Installation du centre de monitoring : Docker - Niveau de surveillance
souhaité : complet

------------------------------------------------------------------------

## 1. Objectifs fonctionnels

Le système doit permettre de :

1.  **Analyser les visiteurs** : volume de visites, pages consultées,
    parcours, événements importants, pays et localisation approximative.
2.  **Surveiller la sécurité** : requêtes suspectes, échecs de
    connexion, scans de chemins sensibles, règles WAF déclenchées et
    comportements inhabituels.
3.  **Suivre les performances** : disponibilité, temps de réponse,
    erreurs applicatives et métriques techniques accessibles.
4.  **Centraliser les journaux** : collecter et consulter les logs
    applicatifs et les événements disponibles chez les hébergeurs.
5.  **Déclencher des alertes** : notifications Telegram ou e-mail en cas
    d'incident.

> Important : l'analyse des visiteurs, la supervision technique et la
> détection des menaces sont trois fonctions différentes. Aucun outil
> unique ne fournit une visibilité parfaite sur les trois.

## 2. Architecture recommandée

``` text
                   VISITEURS / INTERNET
                            |
                            v
              +---------------------------+
              |       PLATEFORMES         |
              | Ticket Roogo / Discame    |
              | ZinaFast / autres         |
              +---------------------------+
                            |
                            v
              +---------------------------+
              |        CLOUDFLARE         |
              | DNS / CDN / WAF / DDoS    |
              | Analytics / Security     |
              +---------------------------+
                            |
             +--------------+----------------+
             |              |                |
             v              v                v
      +-------------+ +-------------+ +-------------+
      |  PostHog    | |   Sentry    | | Logs apps   |
      | Visiteurs   | | Erreurs     | | Django/API  |
      +-------------+ +-------------+ +-------------+
             |              |                |
             +--------------+----------------+
                            |
                            v
             +--------------------------------+
             |       CENTRE DOCKER            |
             |                                |
             | Uptime Kuma : disponibilité    |
             | Prometheus : métriques         |
             | Grafana : tableaux de bord     |
             | Loki + Alloy : journaux        |
             +--------------------------------+
                            |
                            v
             +--------------------------------+
             | ALERTES ET SUPERVISION         |
             | Telegram / e-mail              |
             | Incidents / tendances / rapports|
             +--------------------------------+
```

### 2.1 Composants et responsabilités

  -----------------------------------------------------------------------
  Outil                   Fonction                Mode de déploiement
  ----------------------- ----------------------- -----------------------
  Cloudflare              DNS, CDN, WAF,          Cloud
                          protection DDoS et      
                          événements de sécurité  

  Uptime Kuma             Surveillance HTTP(s),   Docker
                          API, certificats et     
                          disponibilité           

  Grafana                 Tableaux de bord et     Docker
                          visualisation           

  Prometheus              Collecte et stockage de Docker
                          métriques               

  Grafana Loki            Agrégation et           Docker
                          consultation des        
                          journaux                

  Grafana Alloy           Collecte et             Docker ou agents
                          acheminement des        adaptés
                          logs/métriques          

  PostHog                 Analyse des visiteurs,  Cloud au départ
                          parcours et événements  

  Sentry                  Erreurs applicatives et Cloud au départ
                          suivi des performances  

  Telegram Bot            Notifications et        Service externe
                          alertes                 
  -----------------------------------------------------------------------

### 2.2 Pourquoi commencer avec PostHog et Sentry dans le cloud ?

L'auto-hébergement de PostHog peut demander des ressources importantes
et une maintenance dédiée. Pour un premier déploiement, PostHog Cloud
permet de valider l'instrumentation et les tableaux de bord avant
d'envisager une installation autonome.

Sentry Cloud permet également de commencer à suivre les erreurs Django
et JavaScript sans ajouter immédiatement une autre infrastructure
lourde.

### 2.3 Limites liées aux hébergeurs

Les applications hébergées sur Railway ou Vercel ne donnent pas
nécessairement accès aux journaux système de leurs machines hôtes. Le
monitoring devra donc s'appuyer sur : - les logs et métriques exposés
par les plateformes d'hébergement ; - les logs générés par les
applications ; - les événements Cloudflare ; - des endpoints de santé et
des métriques applicatives ; - des agents uniquement lorsque l'accès au
système hôte est autorisé.

Wazuh pourra être envisagé plus tard pour les machines et serveurs que
nous contrôlons directement. Il n'est pas prioritaire pour les
plateformes serverless ou les environnements managés où l'installation
d'un agent système n'est pas possible.

------------------------------------------------------------------------

## 3. Organisation du projet

Répertoire de travail proposé :

``` text
E:\ZSR-TechNum\monitoring\
│
├── docker-compose.yml
├── .env
├── uptime-kuma\
├── grafana\
│   ├── provisioning\
│   └── dashboards\
├── prometheus\
│   └── prometheus.yml
├── loki\
│   └── loki-config.yml
├── alloy\
│   └── config.alloy
├── alerts\
├── backups\
└── documentation\
```

Les fichiers de configuration seront conservés sur le SSD. Les données
persistantes seront placées dans des volumes Docker ou des répertoires
dédiés selon le service. Il faudra vérifier les performances et la
fiabilité du SSD externe, notamment après une déconnexion ou une mise en
veille.

**Recommandation d'exploitation :** le PC sert à construire et tester le
système. Pour une supervision réellement disponible 24 h/24, déplacer
ensuite le centre vers un VPS fiable. Si le PC est éteint, déconnecté ou
en panne, il ne pourra pas surveiller les plateformes pendant cette
période.

------------------------------------------------------------------------

## 4. Déploiement progressif

Le déploiement est divisé en six étapes :

1.  Installer Uptime Kuma et vérifier les plateformes.
2.  Configurer Cloudflare et examiner les événements de sécurité.
3.  Installer Grafana, Prometheus et Loki.
4.  Connecter PostHog et Sentry aux applications.
5.  Configurer la collecte des événements de sécurité et les règles de
    détection.
6.  Mettre en place les alertes Telegram et les procédures de réponse.

Ne pas installer tous les composants en une seule fois. Valider chaque
étape avant de continuer.

------------------------------------------------------------------------

# 5. Étape 1 --- Installer Uptime Kuma

## 5.1 Vérifier Docker

Ouvrir PowerShell et exécuter :

``` powershell
docker --version
docker compose version
docker info
```

Les commandes doivent fonctionner et Docker Desktop doit être démarré.

## 5.2 Créer le répertoire

``` powershell
New-Item -ItemType Directory -Force -Path "E:\ZSR-TechNum\monitoring"
Set-Location "E:\ZSR-TechNum\monitoring"
```

## 5.3 Créer le fichier Docker Compose

Exécuter ce bloc dans PowerShell :

``` powershell
@'
services:
  uptime-kuma:
    image: louislam/uptime-kuma:2
    container_name: zsr-uptime-kuma
    restart: unless-stopped
    ports:
      - "127.0.0.1:3001:3001"
    volumes:
      - uptime-kuma-data:/app/data
    environment:
      TZ: Africa/Casablanca

volumes:
  uptime-kuma-data:
'@ | Set-Content -Encoding utf8 docker-compose.yml
```

**Explication :** - `restart: unless-stopped` : redémarre le conteneur
après un redémarrage de Docker, sauf arrêt volontaire. -
`127.0.0.1:3001:3001` : rend l'interface accessible uniquement depuis la
machine locale. - `uptime-kuma-data` : conserve les données lors de la
recréation du conteneur. - `TZ` : définit le fuseau horaire du
conteneur.

> Note : l'utilisation du tag majeur `2` permet de suivre la branche
> Uptime Kuma 2. Pour une installation de production, vérifier la
> documentation et envisager de fixer une version précise après
> validation.

## 5.4 Démarrer le service

``` powershell
docker compose up -d
docker compose ps
```

Le conteneur `zsr-uptime-kuma` doit apparaître comme démarré.

Pour consulter les logs :

``` powershell
docker compose logs -f uptime-kuma
```

## 5.5 Ouvrir le tableau de bord

Ouvrir :

<http://localhost:3001>

Créer le compte administrateur avec un mot de passe robuste. Activer la
double authentification si elle est proposée.

Documentation : [Uptime Kuma ---
GitHub](https://github.com/louislam/uptime-kuma).

## 5.6 Ajouter les premières plateformes

Dans Uptime Kuma, créer un moniteur de type **HTTP(s)** pour chaque site
:

  Nom            Type      URL
  -------------- --------- ------------------------------------
  Ticket Roogo   HTTP(s)   `https://ticket-roogo.com`
  Discame        HTTP(s)   Domaine de production à renseigner
  ZinaFast       HTTP(s)   `https://zinafast.com`

Réglages de départ : - Intervalle : 60 secondes. - Timeout : valeur
raisonnable adaptée à l'application. - Suivi du certificat SSL : activé
si disponible. - Notifications : à configurer à l'étape 6.

Ajouter ensuite les endpoints de santé des API, par exemple `/health/`
ou `/api/health/`, uniquement après les avoir créés et sécurisés dans
les applications.

------------------------------------------------------------------------

# 6. Étape 2 --- Configurer Cloudflare

Pour chaque domaine : 1. Vérifier où sont gérés les DNS. 2. Ajouter le
domaine à Cloudflare si ce n'est pas déjà fait. 3. Vérifier les
enregistrements DNS avant tout changement de nameservers. 4. Activer les
protections adaptées et le SSL/TLS. 5. Examiner les tableaux de bord
Analytics et Security. 6. Configurer des règles WAF et de limitation de
débit progressivement, en surveillant les faux positifs.

Événements à examiner : - requêtes bloquées ou contestées ; - chemins
sensibles demandés ; - pics de trafic ; - pays et adresses IP sources
; - règles de sécurité déclenchées ; - comportements de bots.

**Attention :** les fonctionnalités et la profondeur des journaux
dépendent de l'offre Cloudflare. Sur certaines offres, les événements
détaillés sont échantillonnés. Cloudflare ne voit pas nécessairement les
actions réalisées à l'intérieur de l'application après une requête
autorisée.

Site : [Cloudflare](https://www.cloudflare.com/).

------------------------------------------------------------------------

# 7. Étape 3 --- Installer Grafana, Prometheus et Loki

Cette étape sera réalisée après validation d'Uptime Kuma.

### Rôles

-   **Prometheus** collecte les métriques exposées par les applications
    et services.
-   **Grafana** permet de construire des tableaux de bord.
-   **Loki** centralise et interroge les journaux.
-   **Alloy** collecte et transmet les logs et métriques vers les
    composants concernés.

### Métriques à suivre

-   disponibilité des services ;
-   temps de réponse HTTP ;
-   nombre de requêtes ;
-   taux d'erreurs HTTP 4xx et 5xx ;
-   consommation CPU et mémoire lorsque ces métriques sont accessibles ;
-   état des bases de données et files de tâches lorsque l'application
    expose ces informations.

### Journaux à centraliser

-   erreurs Django ;
-   erreurs API ;
-   échecs de connexion ;
-   accès administrateur ;
-   événements de paiement ou opérations sensibles, sans enregistrer de
    données de carte ou secrets ;
-   erreurs de tâches asynchrones.

Ne jamais collecter les mots de passe, jetons d'accès, clés API, cookies
de session ou données personnelles non nécessaires dans les logs.

Documentation : - [Grafana](https://grafana.com/docs/grafana/latest/) -
[Prometheus](https://prometheus.io/docs/) -
[Loki](https://grafana.com/docs/loki/latest/) - [Grafana
Alloy](https://grafana.com/docs/alloy/latest/)

------------------------------------------------------------------------

# 8. Étape 4 --- Connecter PostHog et Sentry

## 8.1 PostHog : comprendre les visiteurs

PostHog permettra de mesurer : - visiteurs et utilisateurs actifs ; -
pages consultées ; - parcours de navigation ; - inscriptions et
connexions ; - actions importantes (réservation, achat, création de
billet, etc.) ; - pays et localisation approximative selon les données
disponibles.

Il faudra installer le SDK adapté au frontend de chaque plateforme et
définir un plan d'événements cohérent.

Exemples d'événements : - `page_viewed` - `user_signed_up` -
`user_logged_in` - `ticket_purchased` - `booking_created`

Éviter d'envoyer des informations personnelles sensibles dans les
propriétés d'événements. Configurer le consentement et les paramètres de
confidentialité conformément aux règles applicables.

Site : [PostHog](https://posthog.com/).

## 8.2 Sentry : suivre les erreurs

Intégrer le SDK Sentry dans : - les applications Django ; - les API
Python ; - les interfaces JavaScript ou Next.js.

Suivre : - exceptions ; - erreurs frontend ; - erreurs backend ; -
requêtes lentes ; - versions déployées et régressions.

Ne pas transmettre de secrets ou de données personnelles inutiles dans
les rapports d'erreur. Configurer le filtrage et la suppression des
données sensibles.

Site : [Sentry](https://sentry.io/).

------------------------------------------------------------------------

# 9. Étape 5 --- Détection des activités suspectes

La détection doit combiner les événements Cloudflare, les logs
applicatifs et, lorsque possible, les journaux des serveurs.

  -----------------------------------------------------------------------
  Type d'événement                    Données utiles
  ----------------------------------- -----------------------------------
  Échecs de connexion répétés         IP, date, compte ciblé, nombre de
                                      tentatives

  Force brute suspectée               fréquence, comptes ciblés,
                                      résultats

  Scan de chemins sensibles           URL demandée, code HTTP, fréquence

  Injection suspectée                 règle WAF déclenchée, chemin,
                                      métadonnées expurgées

  Accès administrateur                compte, date, adresse IP, résultat

  Activité API inhabituelle           endpoint, fréquence, code HTTP

  Modification sensible               utilisateur, action, horodatage
  -----------------------------------------------------------------------

### Principes de détection

-   Définir des seuils raisonnables.
-   Distinguer les événements bloqués des requêtes simplement signalées.
-   Corréler les événements avant de conclure à une attaque.
-   Éviter de bloquer automatiquement une adresse IP sur la base d'un
    seul événement.
-   Conserver un historique limité et justifié.
-   Documenter les actions prises et les faux positifs.

Wazuh pourra être ajouté ultérieurement pour surveiller les machines et
serveurs administrés directement par ZSR-TechNum.

Site : [Wazuh](https://wazuh.com/).

------------------------------------------------------------------------

# 10. Étape 6 --- Alertes Telegram

Créer un bot Telegram avec BotFather, récupérer son token et obtenir le
`chat_id`.

**Sécurité :** - conserver le token dans un fichier `.env` non versionné
; - ne jamais publier le token dans GitHub ; - limiter les personnes
pouvant accéder au bot ; - renouveler le token s'il est exposé.

Alertes à prévoir :

  Priorité      Exemple                                Notification
  ------------- -------------------------------------- --------------
  Critique      Plateforme indisponible                Immédiate
  Critique      Série d'échecs de connexion anormale   Immédiate
  Haute         Hausse importante des erreurs 5xx      Immédiate
  Moyenne       Certificat SSL bientôt expiré          Préventive
  Moyenne       Temps de réponse dégradé               Selon seuil
  Information   Nouveau déploiement                    Facultative

Uptime Kuma possède des intégrations de notification. Grafana peut
également gérer des règles d'alerte et des points de contact.

------------------------------------------------------------------------

# 11. Tableau de bord final

Le Monitoring Center devra proposer les vues suivantes :

## Vue générale

-   état de chaque plateforme ;
-   disponibilité sur 24 heures et 30 jours ;
-   temps de réponse ;
-   incidents en cours ;
-   dernières alertes.

## Vue visiteurs

-   visiteurs par jour ;
-   pays et localisation approximative ;
-   pages les plus consultées ;
-   parcours ;
-   événements métier.

## Vue sécurité

-   événements Cloudflare ;
-   requêtes bloquées ;
-   IP sources ;
-   échecs de connexion ;
-   scans et comportements inhabituels ;
-   historique des incidents.

## Vue performances

-   erreurs 4xx et 5xx ;
-   temps de réponse ;
-   métriques disponibles ;
-   erreurs Sentry ;
-   journaux Loki.

## Vue disponibilité

-   statut des sites et API ;
-   certificats SSL ;
-   historique des interruptions ;
-   temps de fonctionnement.

------------------------------------------------------------------------

# 12. Sécurité, confidentialité et exploitation

1.  Ne pas exposer directement Grafana, Uptime Kuma, Prometheus ou Loki
    sur Internet.
2.  Conserver les interfaces d'administration derrière un accès privé ou
    un VPN.
3.  Utiliser des mots de passe robustes et la double authentification
    lorsque disponible.
4.  Ne jamais publier les fichiers `.env`.
5.  Sauvegarder les volumes et configurations Docker.
6.  Tester périodiquement la restauration des sauvegardes.
7.  Mettre à jour les images Docker de manière contrôlée.
8.  Limiter la collecte de données personnelles et définir une durée de
    conservation.
9.  Informer les utilisateurs et recueillir le consentement lorsque cela
    est requis.
10. Protéger les clés API, tokens et secrets dans les journaux.

### Fichier `.gitignore` recommandé

``` gitignore
.env
.env.*
!.env.example
backups/
**/data/
```

Ne pas ajouter les sauvegardes ou données contenant des informations
sensibles dans un dépôt public.

------------------------------------------------------------------------

# 13. Plan de réalisation

  -----------------------------------------------------------------------
  Phase                   Travail                 Critère de validation
  ----------------------- ----------------------- -----------------------
  1                       Uptime Kuma             Les sites sont
                                                  surveillés

  2                       Cloudflare              Les domaines et
                                                  événements sont
                                                  visibles

  3                       Grafana / Prometheus /  Métriques et logs
                          Loki / Alloy            consultables

  4                       PostHog / Sentry        Événements visiteurs et
                                                  erreurs remontent

  5                       Détection sécurité      Scénarios de test
                                                  détectés sans faux
                                                  blocage excessif

  6                       Telegram                Alertes reçues et
                                                  testées

  7                       Durcissement et         Supervision disponible
                          migration VPS           24 h/24
  -----------------------------------------------------------------------

## 14. Première mission : checklist

-   [ ] Vérifier `docker --version`.
-   [ ] Vérifier `docker compose version`.
-   [ ] Vérifier `docker info`.
-   [ ] Créer `E:\ZSR-TechNum\monitoring`.
-   [ ] Créer `docker-compose.yml`.
-   [ ] Démarrer Uptime Kuma.
-   [ ] Vérifier le conteneur avec `docker compose ps`.
-   [ ] Ouvrir `http://localhost:3001`.
-   [ ] Créer le compte administrateur.
-   [ ] Ajouter les moniteurs Ticket Roogo, Discame et ZinaFast.
-   [ ] Vérifier que les trois plateformes remontent correctement leur
    état.

**Commande de diagnostic :**

``` powershell
Set-Location "E:\ZSR-TechNum\monitoring"
docker compose ps
docker compose logs --tail 100 uptime-kuma
```

Une fois cette première étape validée, poursuivre avec la configuration
Cloudflare.

------------------------------------------------------------------------

## 15. Références officielles

-   [Cloudflare](https://www.cloudflare.com/)
-   [Uptime Kuma --- GitHub](https://github.com/louislam/uptime-kuma)
-   [Grafana documentation](https://grafana.com/docs/grafana/latest/)
-   [Prometheus documentation](https://prometheus.io/docs/)
-   [Loki documentation](https://grafana.com/docs/loki/latest/)
-   [Grafana Alloy
    documentation](https://grafana.com/docs/alloy/latest/)
-   [PostHog](https://posthog.com/)
-   [Sentry](https://sentry.io/)
-   [Wazuh](https://wazuh.com/)

**Document de travail --- ZSR-TechNum Monitoring Center**\
Version 1.0 --- 28 décembre 2026
