"""Messages techniques traduits en français courant : ce que c'est, si c'est grave, quoi faire.

L'ordre compte : la première règle reconnue l'emporte. Gravité :
  erreur, attention  problème à traiter
  calme              le serveur crie, mais il n'y a rien à faire
  info               vie normale du serveur
"""
import re

RIEN = "Rien à faire."
_REGLES = (
    # Attaques et robots
    ("robot-next", "calme", r'Failed to find Server Action "\w{1,3}"', "Un robot a testé une faille connue",
     "Il envoie une fausse commande pour voir si votre site est mal protégé. Votre site ne l'a pas reconnue et l'a refusée.",
     "Demandez à votre développeur si Next.js, le logiciel du site, est à jour : c'est ce que ce robot vérifie."),
    ("page-ancienne", "calme", r"Failed to find Server Action", "Une page n'était plus à jour",
     "Un visiteur avait gardé une page ouverte pendant une mise à jour du site, ou un robot a envoyé une vieille commande.",
     "Rien à faire si cela reste rare. Recharger la page suffit au visiteur."),
    ("hote", "calme", r"DisallowedHost|Invalid HTTP_HOST header", "Une demande est arrivée sous un autre nom",
     "Un robot a appelé votre serveur avec une adresse qui n'est pas la vôtre. La demande a été refusée.", RIEN),
    ("csrf", "attention", r"CSRF|Forbidden \(Origin checking", "Un formulaire a été refusé",
     "Le site n'a pas pu vérifier que le formulaire venait bien de lui. C'est un robot, ou une page restée ouverte trop longtemps.",
     "Si des clients se plaignent de ne pas pouvoir envoyer un formulaire, prévenez votre développeur."),
    # Base de données
    ("base-mdp", "erreur", r"password authentication failed|Access denied for user|WRONGPASS|NOAUTH", "La base de données refuse le mot de passe",
     "Un programme essaie d'entrer avec un mauvais mot de passe. C'est un réglage oublié, ou quelqu'un qui essaie d'entrer.",
     "Vérifiez que le site marche. Si oui, demandez à votre développeur qui essaie de se connecter."),
    ("base-pleine", "erreur", r"too many (clients|connections)|remaining connection slots|QueuePool limit", "La base de données est débordée",
     "Trop de demandes arrivent en même temps. Des visiteurs voient sans doute des erreurs.", "Prévenez votre développeur aujourd'hui."),
    ("base-structure", "erreur", r"(relation|column|table) .*(does not exist|doesn't exist)|no such (table|column)|UndefinedTable|UndefinedColumn",
     "Le site cherche une information qui n'existe pas", "La base de données n'a pas suivi la dernière mise à jour du site.",
     "Prévenez votre développeur : une étape de la mise à jour a sans doute été oubliée."),
    ("base-coupee", "erreur", r"could not connect to server|connection to server .* failed|server closed the connection unexpectedly|"
     r"Can't connect to MySQL|OperationalError|Error \d* ?connecting to .*:6379", "Le site n'arrive pas à joindre sa base de données",
     "Sans elle, les pages qui affichent vos données ne marchent plus.", "Vérifiez que la base est en marche chez votre hébergeur, puis prévenez votre développeur."),
    ("doublon", "attention", r"duplicate key value|Duplicate entry|UNIQUE constraint failed|UniqueViolation", "Une information existait déjà",
     "Quelqu'un a tenté d'enregistrer deux fois la même chose, par exemple en cliquant deux fois.", "Si cela revient souvent, signalez-le à votre développeur."),
    ("blocage", "attention", r"deadlock|lock timeout|database is locked", "Deux opérations se sont gênées",
     "Elles voulaient modifier la même information au même moment. L'une des deux a été annulée.", "Si cela revient souvent, signalez-le à votre développeur."),
    # Ressources
    ("memoire", "erreur", r"out of memory|OOMKilled|MemoryError|heap limit|\bENOMEM\b", "Le serveur a manqué de mémoire",
     "Le site a pu s'arrêter puis redémarrer.", "Si cela revient, prenez une offre avec plus de mémoire."),
    ("disque", "erreur", r"no space left on device|\bENOSPC\b|disk (is )?full", "L'espace de stockage est plein",
     "Le site ne peut plus rien enregistrer : commandes et inscriptions risquent d'échouer.", "Augmentez l'espace chez votre hébergeur maintenant."),
    ("trop-long", "erreur", r"WORKER TIMEOUT|worker .*(was sent SIGKILL|timed out)", "Une page a mis trop longtemps",
     "Le serveur a abandonné. Le visiteur a vu une erreur.", "Dans « Demandes », cherchez la page la plus lente et signalez-la à votre développeur."),
    # Services extérieurs
    ("email", "erreur", r"SMTP\w*Error|SMTPAuthentication|(failed|error|unable).{0,40}(send|sending).{0,20}e?mail", "Un e-mail n'est pas parti",
     "Vos clients peuvent ne pas recevoir leurs confirmations.", "Vérifiez votre compte chez le service d'envoi d'e-mails : clé, solde, adresse validée."),
    ("trop-de-demandes", "attention", r"\b429\b.{0,30}Too Many|rate.?limit|Too Many Requests", "Trop de demandes en peu de temps",
     "Un service a demandé de ralentir. Il redevient disponible tout seul.", "Si cela revient chaque jour, prévenez votre développeur."),
    ("certificat", "erreur", r"certificate (has expired|verify failed)|CERT_HAS_EXPIRED|self.signed certificate", "Une connexion sécurisée a échoué",
     "Le certificat d'un service utilisé par votre site n'est pas valable.", "Prévenez votre développeur."),
    ("nom", "erreur", r"ENOTFOUND|EAI_AGAIN|Name or service not known|getaddrinfo|Temporary failure in name resolution", "Un service est introuvable",
     "Votre site appelle un autre service dont l'adresse ne répond pas.", "Si une fonction du site ne marche plus, prévenez votre développeur."),
    ("injoignable", "erreur", r"ECONNREFUSED|Connection refused|ETIMEDOUT|ConnectTimeout|ReadTimeout|fetch failed|ConnectionError", "Un service n'a pas répondu",
     "Votre site a appelé un autre service (paiement, base de données, API…) sans obtenir de réponse.",
     "Essayez votre site. Si une fonction ne marche plus, prévenez votre développeur."),
    ("depart", "calme", r"Broken pipe|ECONNRESET|Connection reset by peer|client disconnected|\baborted\b", "Un visiteur est parti avant la fin",
     "Il a fermé la page ou perdu sa connexion pendant le chargement.", RIEN),
    # Code du site
    ("jeton", "calme", r"(jwt|token|signature).{0,20}(has )?expired|TokenExpired", "Une session a expiré",
     "Un visiteur connecté depuis longtemps doit se reconnecter. C'est normal.", RIEN),
    ("module", "erreur", r"ModuleNotFoundError|Cannot find module|ImportError", "Il manque un morceau du programme",
     "La dernière mise à jour du site est incomplète.", "Remettez la version précédente, puis prévenez votre développeur."),
    ("droits", "erreur", r"permission denied|EACCES|PermissionError", "Le programme n'a pas le droit de faire une action",
     "Il n'a pas pu lire ou écrire un fichier, ou lire une donnée.", "Prévenez votre développeur."),
    ("introuvable", "attention", r"^(WARNING.{0,40})?Not Found: ", "Une page demandée n'existe pas",
     "Un lien est cassé, ou un robot essaie des adresses au hasard.", "Si l'adresse ressemble à l'une de vos pages, corrigez le lien."),
    ("refuse", "calme", r"^(WARNING.{0,40})?(Unauthorized|Forbidden)", "Un accès a été refusé",
     "Quelqu'un a demandé une page réservée sans être connecté. Votre site l'a bien refusé.", RIEN),
    ("saisie", "attention", r"^(WARNING.{0,40})?(Bad Request|Method Not Allowed)", "Une demande était mal formulée",
     "Un formulaire mal rempli, ou un robot.", "Rien à faire si cela reste rare."),
    # Remarques pour développeur
    ("tri", "calme", r"UnorderedObjectListWarning|paginator = self\.", "Une liste n'est pas triée",
     "Un même élément peut apparaître sur deux pages d'une liste.", "Pas urgent : à signaler à votre développeur lors de la prochaine mise à jour."),
    ("vieilli", "calme", r"Deprecat|ExperimentalWarning", "Une partie du programme vieillit",
     "Elle marche encore, mais devra être remplacée un jour.", "Pas urgent : à voir lors de la prochaine mise à jour."),
    ("sans-corps", "calme", r"sent body bytes on a no-body response", "Détail technique sans effet", "Le serveur a corrigé tout seul une réponse mal formée.", RIEN),
    # Vie normale
    ("sauvegarde", "info", r"checkpoint (starting|complete)|Background saving|DB saved on disk|Fork CoW for RDB|changes in \d+ seconds",
     "La base de données enregistre ses données",
     "Opération automatique et normale.", RIEN),
    ("demarrage",
     "info", r"Starting Container|Booting worker|Listening (at|on)|Started server process|Application startup complete|ready (in|to accept)|Ready in|Starting gunicorn",
     "Un programme a démarré", "C'est normal après une mise à jour ou pour une tâche programmée.", RIEN),
    ("arret", "info", r"Stopping Container|Shutting down|Worker exiting|SIGTERM", "Un programme s'est arrêté",
     "C'est normal pendant une mise à jour ou à la fin d'une tâche programmée.", RIEN),
)
REGLES = [(i, g, re.compile(motif, re.I), {"titre": titre, "sens": sens, "faire": faire}) for i, g, motif, titre, sens, faire in _REGLES]
INCONNUE = {
    "erreur": {"titre": "Une erreur que Monitor ne sait pas encore expliquer", "sens": "Une action a échoué dans votre site.",
               "faire": "Essayez les étapes importantes de votre site, puis envoyez le détail à votre développeur."},
    "attention": {"titre": "Un avertissement du programme", "sens": "Le site a continué de marcher, mais quelque chose l'a gêné.",
                  "faire": "Si cela revient souvent, envoyez le détail à votre développeur."},
}


def expliquer(texte):
    """(identifiant, gravité, explication) ou None. Seul le début compte : la suite est le détail de l'erreur."""
    debut = texte[:400]
    return next(((i, g, clair) for i, g, motif, clair in REGLES if motif.search(debut)), None)
