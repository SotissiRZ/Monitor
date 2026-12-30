// État partagé par les pages : dernière réponse du serveur et questions qu'on lui pose souvent.
export const etat = { donnees: null, recharger: async () => {} };

export const ORDRE = ["critique", "haute", "moyenne", "info"];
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

export function verdict() {
  const d = etat.donnees, pb = reelles();
  if (Date.now() / 1000 - d.dernier_cycle > 300) return ["critique", "La surveillance est bloquée", "Aucun contrôle depuis plus de 5 minutes : redémarrez le service."];
  if (!d.internet) return ["moyenne", "Le moniteur n'a plus Internet", "L'état des sites est inconnu pour le moment."];
  if (pb.length) return [pb[0].gravite, pb.length === 1 ? "1 problème à traiter" : `${pb.length} problèmes à traiter`, pb[0].titre];
  if (!d.plateformes.length) return ["inconnu", "Aucun site surveillé", "Ajoutez votre premier site pour commencer."];
  if (!d.plateformes.every(p => p.cibles.every(c => c.dernier))) return ["inconnu", "Première vérification en cours", "Résultats dans moins d'une minute."];
  return ["ok", "Tout fonctionne", "Aucun incident en cours sur vos sites."];
}

// Ce qu'il reste à configurer. Affiché dans Réglages, avec un compteur dans le menu.
export function branchements() {
  const { branchements: b, plateformes } = etat.donnees, sans = plateformes.filter(p => !p.railway), muets = plateformes.filter(p => !p.reglages.stats);
  return [
    { nom: "E-mails d'alerte (Brevo)", ton: !b.email || b.envoi ? "critique" : "ok",
      texte: !b.email ? "Aucune alerte ne peut vous parvenir. Renseignez BREVO_API_KEY, ALERTE_EMAIL_DE et ALERTE_EMAIL_A, puis relancez." : b.envoi || "Configurés." },
    { nom: "Utilisateurs (connecteur)", ton: muets.length ? "info" : "ok",
      texte: muets.length ? `À installer sur ${muets.map(p => p.nom).join(", ")} : voir connecteurs/django/README.md.` : "Installé sur tous les sites." },
    { nom: "Trafic (Railway)", ton: sans.length ? "info" : "ok",
      texte: sans.length ? `À brancher pour ${sans.map(p => p.nom).join(", ")} : bouton « Modifier » du site, puis Options.` : "Branchées pour tous les sites." },
    { nom: "Surveillance du moniteur", ton: b.signe_de_vie ? "ok" : "info",
      texte: b.signe_de_vie ? "healthchecks.io vous prévient si le moniteur s'arrête." : "Utile une fois en ligne : créez un contrôle sur healthchecks.io et renseignez SIGNE_DE_VIE_URL." },
    { nom: "Conservation de l'historique", ton: b.stockage ? "ok" : "critique",
      texte: b.stockage ? "Les données survivent aux redémarrages, pendant 90 jours." : "Historique effacé à chaque déploiement : ajoutez un volume Railway monté sur /data." },
  ];
}
