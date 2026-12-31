# Monitor — Cahier des charges

Version 3.0 — 30 décembre 2026. Ouverture au public. Remplace la version 1.0, conservée dans [docs/cdc-v1.0-archive.md](docs/cdc-v1.0-archive.md).

## 1. L'essentiel

Monitor répond à trois questions, dans cet ordre :

1. **Est-ce que tout fonctionne ?** Une phrase en haut de l'écran.
2. **Sinon, que faut-il faire ?** Chaque alerte indique le problème, sa gravité et l'action à mener.
3. **Comment évoluent mes plateformes ?** Performances, visiteurs, ressources et sécurité, plateforme par plateforme.

Monitor est ouvert à tous : chacun crée un compte gratuit et surveille jusqu'à 10 sites. Personne ne voit les sites des autres. Les textes évitent les termes techniques ; le détail utile à un développeur est donné à part. Les alertes arrivent par e-mail, envoyées avec Brevo, sans avoir à le consulter.

| Plateforme | Site | API contrôlée |
|---|---|---|
| Ticket Roogo | `www.ticket-roogo.com` | `api.ticket-roogo.com/healthz` |
| Discame | `discame.com` | `api.discame.com/health/` |
| ZinaFast | `www.zinafast.com` | `api.zinafast.com/api/core/platform-info/` (provisoire, voir § 8) |

Ces trois sites sont présents au premier démarrage. **Tout autre site s'ajoute depuis l'interface**, avec « + Ajouter un site » : un nom et une adresse suffisent. L'adresse est vérifiée avant l'enregistrement et les mesures commencent aussitôt.

En option, pour chaque site : l'adresse de santé de son API, un texte qui doit apparaître dans la page, et son jeton Railway. Un site hébergé ailleurs que sur Railway est surveillé aussi, sans les mesures marquées « Jeton » au § 4.

### Comptes et ouverture au public

| Règle | Détail |
|---|---|
| Inscription | Lien reçu par e-mail, valable 2 heures et une seule fois. La réponse ne dit jamais si une adresse a déjà un compte |
| Identité | Prénom et nom demandés à l'inscription, modifiables dans « Mon profil » avec une photo facultative, visible par son seul propriétaire |
| Mot de passe | Saisi deux fois, 10 caractères minimum, enregistré sous forme d'empreinte (scrypt). En changer ferme les autres sessions |
| Cloisonnement | Un site, ses alertes et ses courbes ne sont visibles que de son propriétaire, responsable du service compris |
| Alertes | Envoyées à l'adresse du compte, une fois confirmée. Désactivables |
| Suppression | Efface le compte, ses sites et leur historique |
| Abus | Essais de connexion, inscriptions et ajouts de sites limités. Aucune connexion possible vers un réseau interne |
| Sécurité | Certificat, cadenas, protections du navigateur et e-mails pour tous. La recherche de failles demande de prouver que le site est à soi |

**Avant l'ouverture en ligne** : Brevo configuré, `ADRESSE_PUBLIQUE` renseignée, mentions légales et politique de confidentialité rédigées.

## 2. Ce qui change par rapport à la version 1.0

| Version 1.0 | Version 2.0 | Pourquoi |
|---|---|---|
| Uptime Kuma, Prometheus, Grafana, Loki et Alloy | Une application dédiée, en deux services légers | Cinq outils, donc cinq interfaces et une charge d'exploitation trop lourde pour trois plateformes |
| Centre installé sur le PC et le SSD `E:` | Hébergement sur Railway | Un PC éteint ne surveille rien |
| Hébergement « Railway, Vercel et autres » | Les trois plateformes sont sur Railway | Vérifié le 30/12/2026. L'API Railway fournit ressources, déploiements et journaux d'accès, sans agent à installer |
| Domaine Discame à confirmer | `discame.com` | Vérifié : site et API en ligne |
| Cloudflare présenté comme pare-feu actif | Cloudflare ne gère que le DNS | Le trafic ne passe pas par son proxy : son pare-feu ne voit et ne bloque rien (voir § 8) |
| Sites écrits dans la configuration | Sites ajoutés, modifiés et supprimés depuis l'interface | Aucune modification de code ni redéploiement |
| Alertes en étape 6 | Alertes dès la mise en service | Une supervision sans alerte oblige à regarder l'écran |
| Alertes sans seuils | Seuils chiffrés, réglables dans [backend/plateformes.yml](backend/plateformes.yml) | Une alerte doit être vérifiable |
| Rien ne surveille le moniteur | Signe de vie externe | Si le moniteur tombe, quelqu'un doit le dire |

## 3. Architecture

```text
 Navigateur ──HTTPS + compte ───────> FRONTEND (Caddy : interface)
                                          │ réseau privé Railway
                                          v
 E-mail (Brevo)    <──alertes──────── BACKEND (Python : contrôles, règles, API) ── volume (SQLite)
 healthchecks.io   <──signe de vie──      │
                                          ├──> sites et API, chaque minute
                                          ├──> API Railway, toutes les 5 minutes
                                          └──> certificats, domaines, exposition, toutes les 6 h
```

- **`frontend/`** : interface web. Seul service public ; il transmet `/api` au backend.
- **`backend/`** : surveillance, alertes et données. Aucune adresse publique.

**Limite à connaître.** Le moniteur est chez le même hébergeur que les plateformes. Une panne générale de Railway l'arrêterait aussi. Le signe de vie envoyé à healthchecks.io couvre ce cas : sans nouvelles, ce service externe prévient. Il est donc **obligatoire** en production.

## 4. Ce qui est mesuré

« Actif » : fonctionne sans configuration. « Jeton » : nécessite le jeton Railway de la plateforme. « Connecteur » : nécessite le petit module à installer sur le site (`connecteurs/django`). « Prévu » : voir § 8.

| Domaine | Mesure | Fréquence | État |
|---|---|---|---|
| Disponibilité | Site et API joignables, avec contrôle du contenu | 1 min | Actif |
| | Disponibilité sur 24 h et 30 jours, durée des incidents | 1 min | Actif |
| | Base de données et cache, via le point de santé de l'API | 1 min | Actif, sauf ZinaFast |
| | Pages importantes (connexion, inscription, paiement…), avec texte attendu facultatif | 1 min | À choisir par site |
| | Sauvegardes et tâches automatiques, par un signal envoyé à chaque réussite | 1 min | À brancher, Monitor en ligne |
| Performance | Temps de réponse, comparé à la normale sur 7 jours | 1 min | Actif |
| | Temps de réponse au 95e centile du trafic réel | 5 min | Jeton |
| | Nombre de requêtes par type de réponse (2xx à 5xx) | 5 min | Jeton |
| Ressources | Processeur, mémoire et disque par service | 5 min | Jeton |
| | État et historique des déploiements | 5 min | Jeton |
| Échéances | Certificats HTTPS et noms de domaine. Date saisie à la main si elle est introuvable (`.bf`) | 6 h / 24 h | Actif |
| Sécurité | Fuites : fichiers sensibles, clés secrètes dans le code du site, mode DEBUG, pages techniques, code source, versions | 6 h | Actif |
| | Accès : HTTPS obligatoire, chiffrement, en-têtes, cookies de connexion, accès depuis d'autres sites, administration, documentation de l'API | 6 h | Actif |
| | Domaine : usurpation des e-mails (SPF, DMARC), pare-feu Cloudflare | 6 h | Actif |
| | Version de Django encore maintenue, nombre de comptes administrateurs | 5 min | Connecteur |
| | Échecs de connexion, recherche de failles, trafic massif | 5 min | Jeton |
| Visiteurs | Visiteurs par jour (estimation), pages les plus vues | 5 min | Jeton |
| Utilisateurs | Comptes, inscriptions, connexions, activité du site (commandes, rendez-vous…) | 5 min | Connecteur |
| | Pays, parcours | — | Prévu |
| Applications | Erreurs détaillées, paiements | — | Prévu |

### Visiteurs, quel que soit l'hébergeur

**D'abord Cloudflare, sans toucher au site.** Une clé en lecture seule donne visiteurs, pages vues, pays et menaces. Monitor détecte où le nom de domaine est géré et adapte les étapes ; un domaine acheté ailleurs y reste, seuls ses serveurs de noms changent. Limites : chiffres du domaine entier, robots compris en partie. Une seule source compte les visiteurs de chaque site : ligne de code, puis hébergeur, puis Cloudflare. Tant que les visites du site ne passent pas par Cloudflare (nuage orange), ses chiffres sont ignorés, car ils viennent d'autres adresses du domaine.

**Sinon, une ligne à ajouter.** Une ligne de code (`/m.js`) collée sur le site envoie chaque page vue à `POST /api/visite`. On en tire : visiteurs du jour, pages vues, provenance et type d'appareil. Ni cookie, ni adresse IP enregistrée. Seules les visites parties du domaine du site comptent, avec des limites contre les abus. Si le site a aussi un jeton Railway, les visiteurs ne sont pas comptés deux fois. Railway reste un complément facultatif : ressources, erreurs du serveur et attaques.

## 5. Alertes

| Gravité | Situation | Seuil par défaut |
|---|---|---|
| 🔴 Critique | Site ou API en panne | 2 contrôles ratés de suite |
| 🔴 Critique | Fichier sensible public, clé secrète visible, ou mode DEBUG actif | Dès détection |
| 🔴 Critique | Attaque sur les comptes | 50 échecs de connexion en 15 min |
| 🔴 Critique | Disque presque plein | 95 % |
| 🔴 Critique | Certificat ou domaine sur le point d'expirer | 3 jours / 7 jours |
| 🔴 Critique | Des clients essaient de payer, aucun n'y arrive | Série d'échecs qui n'arriverait par hasard que moins d'une fois en dix mois, d'après le taux de réussite du site |
| 🟠 Haute | Page importante en panne alors que le site répond | 2 contrôles ratés de suite |
| 🟠 Haute | Tâche automatique en échec ou silencieuse | Dès l'échec, ou période dépassée : +30 min (heure), +3 h (jour), +1 j (semaine), +2 j (mois) |
| 🟠 Haute | Nouveau compte administrateur | Dès détection |
| 🟠 Haute | HTTPS non forcé, accès ouvert à tout site, Django non maintenu | Dès détection |
| 🟠 Haute | Service instable | 3 coupures en 1 h |
| 🟠 Haute | Hausse des erreurs 5xx | 5 % des requêtes, et au moins 5 erreurs, en 10 min |
| 🟠 Haute | Processeur, mémoire ou disque élevé | 85 % |
| 🟠 Haute | Déploiement en échec | Dès détection |
| 🟠 Haute | Échecs de connexion répétés | 10 par adresse IP en 15 min |
| 🟠 Haute | Trafic massif d'une seule adresse | 3 000 requêtes en 15 min |
| 🔴 Critique | Le serveur appelle un service de cryptomonnaie | Dès détection |
| 🟠 Haute | Connexions sortantes suspectes : port de pirate, spam direct, balayage | 3 connexions / 5 serveurs d'e-mail / 30 adresses en 15 min |
| 🟠 Haute | Afflux inhabituel | 5 000 demandes ou 200 Mo en 15 min, et 3 fois le record de la semaine |
| 🟠 Haute | Beaucoup de données sortent, sans hausse des visites | 200 Mo en 15 min, et 3 fois le record de la semaine |
| 🟡 Moyenne | Base de données accessible depuis Internet | Dès détection |
| 🟠 Haute | Certificat non renouvelé | 14 jours |
| 🟡 Moyenne | Lenteur | 3 s, ou 2,5 fois la normale, sur 10 min |
| 🟡 Moyenne | Recherche de failles | 10 chemins sensibles par IP en 15 min |
| 🟡 Moyenne | Domaine à renouveler | 30 jours |
| 🟡 Moyenne | Plus aucun paiement | Aux mêmes heures, chacune des 4 dernières semaines en comptait au moins 5 |
| 🟡 Moyenne | Afflux d'inscriptions | 20 en 24 h, et 5 fois plus que d'habitude |
| 🟡 Moyenne | Collecte Railway ou connecteur en échec | 3 échecs de suite |

Les autres points de l'audit de sécurité s'affichent dans l'interface, sans e-mail.

Règles d'envoi :

- **Un problème, un e-mail**, puis un message de rétablissement avec la durée. Plusieurs alertes simultanées sont regroupées. Chaque problème a son cadre : niveau, site, ce qui se passe, ce qu'il faut faire et un bouton vers les étapes (modèles HTML dans `backend/app/modeles/`). Aucun émoji dans les e-mails.
- **Rappel toutes les heures** pour une alerte critique, jusqu'à un clic sur « Je m'en occupe ».
- **Contrôles de sécurité discrets** : une demande toutes les 2 secondes par site. En rafale, l'hébergeur les prend pour une attaque et bloque la surveillance.
- **Second essai avant de compter un échec**, et contrôle de la connexion du moniteur, pour éviter les fausses alertes.
- **Pas de faux rétablissement** : sans donnée récente, l'alerte reste ouverte.
- **Aucun blocage automatique.** Le moniteur informe, la décision reste humaine.

### Résoudre un problème

- **Un guide par problème.** Toute alerte et tout contrôle de sécurité a le sien : un test échoue si l'un d'eux est oublié ([guides.js](frontend/public/js/guides.js), [attaques.js](frontend/public/js/attaques.js)).
- **« Vérifier maintenant » refait la seule mesure utile**, puis dit si c'est réglé. Un point de sécurité est contrôlé seul, sans refaire l'audit complet, et au plus 10 fois par heure et par site, pour ne pas faire bloquer Monitor.
- **Monitor guide, il ne modifie rien.** Les corrections en un clic (Railway, Cloudflare) et l'aide d'une IA viendront ensuite, toujours avec l'accord de la personne.

## 6. Le tableau de bord

Un menu, toujours visible à gauche (derrière un bouton sur téléphone), mène à chaque page. Il liste aussi les sites, avec leur état et leur temps de réponse.

| Page | Contenu |
|---|---|
| **Vue d'ensemble** | Verdict (« Tout fonctionne » ou « 2 problèmes à traiter »), chiffres clés, alertes à traiter, liste des sites, comparaison de leurs temps de réponse |
| **Incidents** | Alertes en cours avec l'action à mener, historique sur 30 jours, filtres par type et par site |
| **Utilisateurs et trafic** | Comptes, inscriptions, connexions, visiteurs et requêtes, au total et par site |
| **Sécurité** | Note sur 100 par site, corrections à faire par ordre d'importance, tableau de tous les contrôles |
| **Résoudre** | Ouverte depuis chaque problème, la cloche et les e-mails : ce qui se passe, les étapes selon l'hébergeur, un message prêt pour le développeur, et « Vérifier maintenant » |
| **Que faire si…** | 43 guides sur les attaques et failles les plus connues, avec recherche. Chacun dit si Monitor le détecte, en voit des indices ou ne le voit pas |
| **Compte** (rond en haut à droite) | Mon profil, Réglages, thème, quitter |
| **Réglages** | Connexions à brancher, test des alertes, sites surveillés, seuils |
| **Page d'un site** | Disponibilité sur 30 jours, puis six onglets : fonctionnement, analyse, pages et tâches, visiteurs, sécurité, incidents |

Une barre fine en bas de chaque page rappelle les chiffres clés : sites surveillés, en ligne, problèmes, disponibilité sur 24 h, vitesse moyenne et heure de la dernière vérification.

Une pastille rouge signale les incidents ouverts dans le menu, et la cloche, en haut à droite, liste les problèmes et les réglages indispensables manquants. Elle ne montre que les nouveautés : une fois vue, une notification n'y revient plus, sauf si le problème s'aggrave. Il reste dans « Incidents » jusqu'à sa résolution.

### Rapport

Chaque site a un rapport d'une page, à enregistrer en PDF, au nom de l'entreprise qui l'envoie :

- **bilan pour un prospect** : note, points à corriger en premier, ce qui est déjà bien ;
- **suivi pour un client** : temps en ligne, pannes, vitesse, échéances sur 30 jours au plus. La période affichée est celle réellement mesurée.

La recherche de failles n'est jamais lancée sur le site d'un tiers sans son accord : l'administrateur doit le confirmer dans la fiche du site.

### Courbes

Graphiques : temps de réponse du site et de l'API ; avec le jeton Railway, trafic, part d'erreurs, temps de réponse réel, processeur, mémoire et disque par service.

- **Périodes** : 1 h, 6 h, 24 h, 7, 30 ou 90 jours, ou dates au choix. Mise à jour automatique en direct.
- **Zoom** : glisser sur une courbe. La précision s'affine, jusqu'à un point par minute pour les temps de réponse.
- **Curseur commun** : survoler un graphique montre le même instant sur tous les autres.
- **Contexte** : seuils d'alerte, incidents, contrôles ratés et déploiements sont dessinés sur les courbes.
- **Pics visibles** : une zone claire montre le minimum et le maximum derrière chaque moyenne.
- **Statistiques** : disponibilité, minimum, moyenne, 95e centile et maximum de la période affichée.
- **Export CSV** de la période, lisible par Excel.

L'écran s'adapte au téléphone. Le thème clair ou sombre suit l'appareil et se change dans le menu du compte. Une couleur est toujours accompagnée d'un symbole et d'un texte.

### Onglet « Analyse » (jeton Railway)

Lu à la demande chez Railway, sur 1 h, 24 h ou 7 jours. Rien n'est enregistré ; adresses IP et paramètres d'adresse sont retirés des demandes, mots de passe et clés sont masqués dans les messages.

- **Demandes** : volume, refus, pannes, attente (50, 95 et 99 %) dans le temps et page par page ; listes des pannes, refus et demandes les plus lentes.
- **Messages du serveur** : recherche, filtre par niveau et par service, suivi en direct toutes les 10 secondes, erreurs identiques regroupées, détail recollé à son erreur.
- **Messages expliqués** : chaque message reconnu devient une phrase simple (ce que c'est, si c'est grave, quoi faire). Le texte d'origine reste derrière « Pour le développeur ». Règles dans `backend/app/explications.py`.
- **Réseau** : données reçues et envoyées, services ouverts sur Internet, adresses que le serveur appelle.
- **Mises en ligne** : chaque version, ses services et l'effet mesuré une heure avant et après.

Limites : 8 000 demandes par version et 5 000 messages par lecture ; au-delà, la page indique depuis quand elle est complète. Le langage de requête de Railway (RailQL) refuse les jetons de projet : pas de requêtes libres. Pas de traces.

Réseau : volumes gardés, adresses lues à la demande. Les connexions des 15 dernières minutes sont examinées toutes les 5 minutes ; 5 000 lignes au plus par lecture. Monitor voit qui parle à qui, jamais le contenu. Il alerte, il ne bloque pas.

## 7. Sécurité et vie privée

- Mot de passe de 12 caractères minimum, essais limités, session de 30 jours.
- Secrets du moniteur dans les variables Railway ou un fichier `.env` jamais publié.
- Jetons Railway saisis dans l'interface, chiffrés en base et jamais réaffichés. Changer `MOT_DE_PASSE` (la variable, pas le mot de passe du compte) oblige à les ressaisir.
- Seules les adresses publiques en HTTPS sont acceptées.
- **Jetons Railway limités à un projet et un environnement.** Ils permettent aussi de modifier le projet : les traiter comme des mots de passe, et ne pas utiliser de jeton de compte.
- Les visiteurs sont comptés par empreinte anonyme, avec une clé renouvelée chaque jour. Leur adresse IP n'est pas enregistrée, sauf si elle figure dans une alerte de sécurité.
- Données conservées 90 jours. Mentionner cette mesure dans la politique de confidentialité de chaque plateforme.
- Sauvegarde : activer les sauvegardes du volume Railway et tester une restauration par trimestre.

## 8. Étapes

| Étape | Travail | Terminé quand |
|---|---|---|
| 1. Mise en ligne | Déployer les deux services, ajouter le volume | Les trois plateformes affichent leur état |
| 2. Alertes | Configurer Brevo et le contrôle healthchecks.io | Le test arrive ; l'arrêt volontaire du backend déclenche une alerte externe |
| 3. Données Railway | Saisir le jeton de projet de chaque site dans « Modifier » | Ressources, requêtes et visiteurs s'affichent |
| 4. Corrections sur les plateformes | Voir la liste ci-dessous | Plus aucun conseil affiché |
| 5. Pare-feu | Activer le proxy Cloudflare, un domaine à la fois | La mention « Pare-feu Cloudflare non actif » disparaît |
| 6. Mesures métier | Sentry partout, PostHog avec consentement, suivi des paiements et des tâches de fond | Une erreur et un achat de test remontent |

Corrections relevées le 30/12/2026 :

- **Ticket Roogo** : ajouter les quatre en-têtes de sécurité sur le site (aucun n'est présent).
- **Ticket Roogo** : `api.ticket-roogo.com/api/version/` indique publiquement quels services de paiement et d'IA sont configurés. Les clés ne fuient pas, mais retirer `keys_detected` de la réponse.
- **Discame** : ajouter l'en-tête `Strict-Transport-Security`.
- **ZinaFast** : créer un point de santé qui interroge la base et Redis, comme celui de Discame.

Pour l'étape 5, régler d'abord Cloudflare en SSL/TLS « Full (strict) » et vérifier que les applications lisent la vraie adresse du visiteur. Sinon, la limitation de tentatives bloquerait tout le monde à la fois.

## 9. Recette

- [ ] Un site s'ajoute depuis l'interface et affiche son état immédiatement.
- [ ] Un site ajouté avec une adresse en erreur déclenche une alerte en moins de 3 minutes.
- [ ] Le bouton « Envoyer un essai » fait arriver un message.
- [ ] Zoomer sur un incident affine les courbes ; « Annuler le zoom » revient à la vue précédente.
- [ ] Sans compte, aucune donnée n'est accessible.
- [ ] L'arrêt du backend est signalé par healthchecks.io.
- [ ] L'historique est conservé après un redéploiement.
- [ ] Dix connexions ratées sur un compte de test déclenchent une alerte.

Installation et développement : [README.md](README.md).
