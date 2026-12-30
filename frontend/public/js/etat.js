// État partagé par les pages : dernière réponse du serveur et questions qu'on lui pose souvent.
export const etat = { donnees: null, recharger: async () => {} };

export const ORDRE = ["critique", "haute", "moyenne", "info"];
export const GRAVITES = { critique: "Urgent", haute: "Important", moyenne: "À surveiller", info: "Conseil" };
export const reelles = pid => etat.donnees.alertes.filter(a => a.gravite !== "info" && (!pid || a.plateforme === pid))
  .sort((a, b) => ORDRE.indexOf(a.gravite) - ORDRE.indexOf(b.gravite) || b.debut - a.debut);
export const conseils = pid => etat.donnees.alertes.filter(a => a.gravite === "info" && (!pid || a.plateforme === pid));
export const cible = (p, genre) => p.cibles.find(c => c.type === genre);

export function situation(p) {
  if (p.cibles.some(c => c.dernier && !c.dernier.ok)) return ["critique", "En panne"];
  const grave = reelles(p.id)[0];
  if (grave) return [grave.gravite, "À surveiller"];
  return cible(p, "site").dernier ? ["ok", "En ligne"] : ["inconnu", "En attente"];
}

const moyenne = v => v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
export function chiffres() {
  const ps = etat.donnees.plateformes, sites = ps.map(p => cible(p, "site"));
  return { sites: ps.length, enLigne: ps.filter(p => p.cibles.every(c => c.dernier?.ok)).length, dispo: moyenne(sites.map(c => c.h24.pct).filter(v => v !== null)),
    vitesse: moyenne(sites.filter(c => c.dernier?.ok).map(c => c.dernier.ms)), problemes: reelles().length };
}

export function verdict() {
  const d = etat.donnees, pb = reelles();
  if (Date.now() / 1000 - d.dernier_cycle > 300) return ["critique", "La surveillance est bloquée", d.compte.admin ? "Aucune vérification depuis plus de 5 minutes : redémarrez le service." : "Les informations affichées peuvent dater. Nous y travaillons."];
  if (!d.internet) return ["moyenne", "La surveillance est coupée d'Internet", "L'état des sites est inconnu pour le moment."];
  if (pb.length) return [pb[0].gravite, pb.length === 1 ? "1 problème à traiter" : `${pb.length} problèmes à traiter`, pb[0].titre];
  if (!d.plateformes.length) return ["inconnu", "Aucun site surveillé", "Ajoutez votre premier site pour commencer."];
  if (!d.plateformes.every(p => p.cibles.every(c => c.dernier))) return ["inconnu", "Première vérification en cours", "Résultats dans moins d'une minute."];
  return ["ok", "Tout fonctionne", "Tous vos sites sont en ligne."];
}

// Les alertes peuvent-elles arriver ?
export function courriels() {
  const { email, compte: c } = etat.donnees;
  if (!email) return { ton: c.admin ? "critique" : "info", court: "Pas encore actif", texte: "L'envoi d'e-mails n'est pas encore activé sur ce service. En attendant, les problèmes s'affichent ici." };
  if (!c.verifie) return { ton: "critique", court: "À confirmer", texte: `Confirmez que ${c.email} est bien à vous pour recevoir les alertes.` };
  if (!c.alertes) return { ton: "info", court: "Désactivé", texte: "Vous avez choisi de ne pas recevoir d'e-mails." };
  if (c.envoi) return { ton: "critique", court: "En échec", texte: c.admin ? c.envoi : "Le dernier e-mail n'est pas parti. Nous réessayons chaque minute." };
  return { ton: "ok", court: "Actif", texte: `Les alertes sont envoyées à ${c.email}.` };
}

// Ce qu'il reste à configurer sur le service, pour son responsable.
export function administration() {
  const { service: s, email, plateformes } = etat.donnees;
  if (!s) return [];
  const sans = plateformes.filter(p => !p.visites), muets = plateformes.filter(p => !p.reglages.stats);
  return [
    { nom: "Envoi d'e-mails (Brevo)", icone: "courrier", ton: email ? "ok" : "critique",
      texte: email ? "Configuré. Les inscriptions passent par un lien reçu par e-mail." : "Sans lui, ni alertes ni inscriptions en ligne. Renseignez BREVO_API_KEY et ALERTE_EMAIL_DE, puis relancez." },
    { nom: "Adresse du service", icone: "globe", ton: s.adresse ? "ok" : "critique", texte: s.adresse || "Renseignez ADRESSE_PUBLIQUE : elle sert dans les liens envoyés par e-mail." },
    { nom: "Conservation de l'historique", icone: "calendrier", ton: s.stockage ? "ok" : "critique",
      texte: s.stockage ? "Les données survivent aux redémarrages, pendant 90 jours." : "Historique effacé à chaque mise à jour : ajoutez un disque permanent monté sur /data." },
    { nom: "Surveillance de Monitor lui-même", icone: "horloge", ton: s.signe_de_vie ? "ok" : "info",
      texte: s.signe_de_vie ? "healthchecks.io vous prévient si Monitor s'arrête." : "Utile une fois en ligne : créez un contrôle sur healthchecks.io et renseignez SIGNE_DE_VIE_URL." },
    { nom: "Visiteurs de vos sites", icone: "pouls", ton: sans.length ? "info" : "ok",
      texte: sans.length ? `À brancher pour ${sans.map(p => p.nom).join(", ")} : onglet « Visiteurs » du site.` : "Mesurés sur tous vos sites." },
    { nom: "Comptes de vos utilisateurs", icone: "audience", ton: muets.length ? "info" : "ok",
      texte: muets.length ? `Connecteur à installer sur ${muets.map(p => p.nom).join(", ")} : voir connecteurs/django/README.md.` : "Connecteur installé sur tous vos sites." },
  ];
}
