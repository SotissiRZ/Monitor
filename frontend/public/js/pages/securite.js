import { badge, carte, entete, indicateur, monogramme, vide } from "../composants.js";
import { el } from "../dom.js";
import { etat } from "../etat.js";

const jours = (v, seuil, grave, quoi) => v === null ? { ton: "inconnu", court: "Inconnu", texte: `Échéance du ${quoi} non trouvée.` }
  : { ton: v <= grave ? "critique" : v <= seuil ? "haute" : "ok", court: `${v} j`, texte: `Le ${quoi} expire dans ${v} jours.` };

// Un contrôle impossible reste « inconnu » : il ne doit jamais passer pour un succès.
export function controles(p) {
  const s = p.securite, { seuils } = etat.donnees, inconnu = { ton: "inconnu", court: "Inconnu", texte: "Contrôle pas encore effectué." };
  const si = (ok, bon, mauvais) => !s ? inconnu : ok(s) ? { ton: "ok", ...bon } : mauvais(s);
  return [
    { nom: "Fichiers sensibles", ...si(x => !x.expose.length, { court: "Protégés", texte: "Aucun fichier de configuration, dépôt ou sauvegarde accessible." }, x => ({ ton: "critique", court: "Exposés", texte: x.expose.join(", ") })) },
    { nom: "Mode DEBUG", ...si(x => !x.debug, { court: "Désactivé", texte: "Les pages d'erreur ne révèlent rien." }, () => ({ ton: "critique", court: "Actif", texte: "Les erreurs révèlent la configuration : mettre DEBUG=False." })) },
    { nom: "En-têtes", ...si(x => !x.manquants.length, { court: "Complets", texte: "Les quatre en-têtes contrôlés sont présents." }, x => ({ ton: "moyenne", court: `${4 - x.manquants.length} sur 4`, texte: `Manquants : ${x.manquants.join(", ")}.` })) },
    { nom: "Pare-feu Cloudflare", ...si(x => x.cloudflare, { court: "Actif", texte: "Le trafic passe par Cloudflare." }, () => ({ ton: "moyenne", court: "Inactif", texte: "Cloudflare gère le DNS seulement : le trafic n'est pas filtré." })) },
    { nom: "Certificat HTTPS", ...jours(p.certificat, seuils.certificat_jours, 3, "certificat") },
    { nom: "Nom de domaine", ...jours(p.domaine, seuils.domaine_jours, 7, "nom de domaine") },
  ];
}

export function monter(z) {
  const chiffres = el("div", { class: "indicateurs" }), corps = el("div", {});
  z.replaceChildren(entete("Sécurité", "Six contrôles faits de l'extérieur, toutes les heures, sur chaque site."), chiffres, corps);
  return function maj() {
    const ps = etat.donnees.plateformes, tous = ps.map(p => [p, controles(p)]), plats = tous.flatMap(t => t[1]), n = (...tons) => plats.filter(c => tons.includes(c.ton)).length;
    chiffres.replaceChildren(
      indicateur("Contrôles réussis", `${n("ok")} / ${plats.length}`, "sur tous les sites", "ok"),
      indicateur("Dangers", String(n("critique", "haute")), n("critique", "haute") ? "à corriger tout de suite" : "aucun danger détecté", n("critique", "haute") ? "critique" : "ok"),
      indicateur("À améliorer", String(n("moyenne")), "protection incomplète", n("moyenne") ? "moyenne" : "ok"));
    if (!ps.length) { corps.replaceChildren(carte(null, vide("inconnu", "Aucun site à contrôler"))); return; }
    const reste = tous.flatMap(([p, cs]) => cs.filter(c => ["critique", "haute", "moyenne"].includes(c.ton)).map(c => [p, c]));
    corps.replaceChildren(
      carte("Tableau de contrôle", el("div", { class: "defile" }, el("table", { class: "matrice" },
        el("thead", {}, el("tr", {}, ["Site", ...tous[0][1].map(c => c.nom)].map(t => el("th", { scope: "col" }, t)))),
        el("tbody", {}, tous.map(([p, cs]) => el("tr", {}, el("th", { scope: "row" }, el("a", { class: "identite", href: `#/site/${p.id}/securite` }, monogramme(p), p.nom)), cs.map(c => el("td", { title: c.texte }, badge(c.ton, c.court))))))))),
      ...(reste.length ? [carte("À corriger", el("ul", { class: "controles" }, reste.map(([p, c]) => el("li", {}, badge(c.ton, c.nom), el("div", {}, el("strong", {}, p.nom), el("span", { class: "doux" }, c.texte))))))] : []));
  };
}
