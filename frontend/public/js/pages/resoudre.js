// « Résoudre » : un problème précis d'un site, ses étapes, le message pour le développeur et la vérification.
import { api, envoyer } from "../api.js";
import { ATTAQUES } from "../attaques.js";
import { annoncer, badge, carte, copier, etapes, segments, vide } from "../composants.js";
import { duree, el, heure, pastille } from "../dom.js";
import { etat, GRAVITES, ORDRE } from "../etat.js";
import { guideDe, HEBERGEURS } from "../guides.js";
import { icone } from "../icones.js";

const SUFFIXES = [[/\.vercel\.app$/, "vercel"], [/\.railway\.app$/, "railway"], [/\.wordpress\.com$/, "wordpress"], [/\.(myshopify|wixsite)\.com$/, "boutique"]];
const deviner = (p, d) => localStorage.getItem(`hebergeur:${p.id}`) || SUFFIXES.find(([r]) => r.test(new URL(p.url).hostname))?.[1] || (d?.vercel ? "vercel" : p.railway ? "railway" : "autre");

export function messageDeveloppeur({ nom, url, titre, constat, dev, technique }) {
  return [`Bonjour,`, "", `Un problème a été relevé sur ${nom} (${url}).`, "", `Problème : ${titre}`, constat && `Constat : ${constat}`,
    technique && `Détail : ${technique}`, `Piste de correction : ${dev}`, "", "Pouvez-vous le corriger et me dire quand c'est fait ? Merci."].filter(x => x !== null && x !== undefined && x !== "" || x === "").join("\n");
}

export const blocDeveloppeur = (texte, sujet) => el("div", {}, el("p", { class: "doux" }, "Vous ne touchez pas à la technique ? Envoyez ce message à la personne qui gère votre site."),
  el("pre", { class: "message" }, texte),
  el("div", { class: "groupe" }, copier(texte), el("a", { class: "bouton", href: `mailto:?subject=${encodeURIComponent(sujet)}&body=${encodeURIComponent(texte)}` }, icone("courrier"), "Par e-mail"),
    el("a", { class: "bouton", href: `https://wa.me/?text=${encodeURIComponent(texte)}`, target: "_blank", rel: "noopener noreferrer" }, icone("externe"), "Par WhatsApp")));

export const liensAttaques = ids => el("ul", { class: "liens-guides" }, ids.map(id => el("li", {}, el("a", { href: `#/guides/${id}` }, icone("fleche"), ATTAQUES[id].titre))));

export function monter(z, pid, cle = "") {
  const site = () => etat.donnees.plateformes.find(p => p.id === pid), g = guideDe(cle);
  if (!g) { z.replaceChildren(vide("inconnu", "Ce guide n'existe pas", "Retrouvez tous les guides dans le menu « Que faire si… ».")); return () => {}; }
  const controle = cle.startsWith("securite:") ? cle.split(":")[1] : null;
  const lireAlerte = () => etat.donnees.alertes.find(a => a.cle === cle), lireControle = () => controle && site().securite.controles.find(c => c.id === controle);
  // Le constat de départ reste affiché, même une fois l'alerte refermée.
  const a0 = lireAlerte(), c0 = lireControle();
  const constat = a0 ? [a0.titre, a0.detail].filter(Boolean).join(". ") : c0 && [c0.texte, c0.technique && `${c0.technique}.`].filter(Boolean).join(" ");
  const statut = el("p", { class: "doux" }), retour = el("div", { class: "resultat", role: "status" }), chez = el("div", { class: "ou" });
  let hebergeur = deviner(site()), arret = false;

  const montrer = (ton, titre, texte) => retour.replaceChildren(pastille(ton), el("div", {}, el("strong", {}, titre), texte && el("p", { class: "doux" }, texte)));
  const conclure = (e, texte) => e === "regle" ? montrer("ok", "C'est réglé !", texte || "Monitor continue de surveiller ce point.")
    : e === "inconnu" ? montrer("inconnu", "Impossible de vérifier pour le moment", texte || "Monitor réessaiera tout seul dans quelques heures.")
      : montrer("moyenne", "Le problème est toujours là", [texte, g.delai].filter(Boolean).join(" ") || "Vérifiez les étapes, puis réessayez dans quelques minutes.");

  // Dire ce qui a changé depuis l'ouverture de la page : une phrase identique ferait croire que rien n'a été vérifié.
  function bilan(c) {
    const quand = `Vérifié sur le site à ${heure(Date.now() / 1000)}`;
    if (!ORDRE.includes(c.ton)) return `${quand}. ${c.texte}`;
    const pareil = c0 && c0.court === c.court && c0.technique === c.technique;
    return `${quand} : ${pareil ? "rien n'a changé" : "cela a changé, mais il reste à faire"}. ${c.technique || c.texte}${c.technique ? "." : ""}${pareil ? " Si la correction vient d'être faite, assurez-vous qu'elle est bien en ligne." : ""}`;
  }

  // Certains contrôles demandent beaucoup de pages, volontairement sans hâte pour ne pas être pris pour une attaque : on attend leur résultat.
  function lireResultat() {
    const c = lireControle();
    return !c || c.ton === "inconnu" || c.texte.endsWith("(dernier résultat connu)") ? conclure("inconnu", "L'hébergeur ne laisse pas Monitor revérifier ce point. Demandez confirmation à votre développeur.") : conclure(ORDRE.includes(c.ton) ? "reste" : "regle", bilan(c));
  }

  async function attendre(avant) {
    montrer("info", "Vérification en cours", "Ce point demande une à deux minutes : Monitor va doucement pour ne pas être bloqué par votre hébergeur. Vous pouvez quitter cette page.");
    for (let i = 0; i < 75 && !arret && z.isConnected; i++) {
      await new Promise(r => setTimeout(r, 4000));
      await etat.recharger();
      if (!etat.donnees || !site()) return;
      if (site().verifie !== avant) return lireResultat();
    }
    if (z.isConnected) conclure("inconnu", "La vérification prend plus de temps que prévu. Le résultat s'affichera dans « Sécurité ».");
  }

  const bouton = el("button", { class: "principal", onclick: async () => {
    bouton.disabled = true; bouton.textContent = "Vérification…";
    try {
      const avant = site().verifie, r = await envoyer("POST", `/api/plateformes/${pid}/verifier`, { cle });
      if (r.fini) { await etat.recharger(); lireResultat(); } else if (r.etat === "en_cours") await attendre(avant); else { conclure(r.etat, r.texte); await etat.recharger(); }
    } catch (e) { montrer("moyenne", "Vérification impossible", e.message); }
    bouton.disabled = false; bouton.textContent = "Vérifier maintenant";
  } }, "Vérifier maintenant");

  function dessinerChez() {
    const l = g.chez && (g.chez[hebergeur] || g.chez.autre);
    chez.replaceChildren(...(!g.chez ? [] : [el("h3", {}, "Où se trouve votre site ?"),
      segments("Hébergeur du site", ...Object.entries(HEBERGEURS).map(([id, nom]) => el("button", { "aria-pressed": id === hebergeur, onclick: () => { hebergeur = id; localStorage.setItem(`hebergeur:${pid}`, id); dessinerChez(); } }, nom))),
      l ? el("ul", { class: "chez" }, l.map(t => el("li", {}, t))) : el("p", { class: "doux" }, "Rien de particulier à faire de ce côté : suivez les étapes ci-dessus.")]));
  }
  dessinerChez();
  if (g.chez && !localStorage.getItem(`hebergeur:${pid}`)) api(`/api/plateformes/${pid}/domaine`).then(d => { if (z.isConnected && !localStorage.getItem(`hebergeur:${pid}`)) { hebergeur = deviner(site(), d); dessinerChez(); } }).catch(() => {});

  const p0 = site(), texte = messageDeveloppeur({ nom: p0.nom, url: p0.url, titre: g.titre, constat, dev: g.dev, technique: a0 && c0?.technique });
  z.replaceChildren(
    el("div", { class: "entete fixe" }, el("div", {}, el("a", { class: "retour", href: controle ? `#/site/${pid}/securite` : `#/site/${pid}/incidents` }, icone("gauche"), p0.nom), el("h1", {}, g.titre), statut), el("div", { class: "groupe" }, bouton)),
    retour,
    el("div", { class: "grille" },
      carte("Ce qui se passe", [el("p", {}, g.passe), constat && el("p", { class: "correction" }, el("b", {}, "Constat "), constat)], "large"),
      carte("Que faire", [etapes(...g.faire), chez], "large"),
      carte("Message pour votre développeur", blocDeveloppeur(texte, `${p0.nom} : ${g.titre.toLowerCase()}`), "large"),
      g.voir && carte("Et si c'est une attaque ?", liensAttaques(g.voir), "large")));

  return function maj() {
    if (!site()) { arret = true; location.hash = "#/"; return; }
    const a = lireAlerte(), c = lireControle(), ton = a?.gravite || (c && ORDRE.includes(c.ton) ? c.ton : null);
    statut.replaceChildren(ton ? badge(ton, GRAVITES[ton]) : badge("ok", "Aucun problème en ce moment"), a ? ` depuis ${duree(etat.donnees.maintenant - a.debut)}` : "");
  };
}
