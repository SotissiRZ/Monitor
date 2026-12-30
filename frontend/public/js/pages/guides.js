// « Que faire si… » : les attaques et failles connues, même celles que Monitor ne peut pas voir.
import { ATTAQUES, FAMILLES, VU } from "../attaques.js";
import { badge, carte, entete, etapes, vide } from "../composants.js";
import { el, pluriel } from "../dom.js";
import { icone } from "../icones.js";
import { blocDeveloppeur } from "./resoudre.js";

const TONS = { oui: "ok", indices: "info", non: "inconnu" };
const simple = t => t.replace(/-/g, "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
let cherche = "";

function fiche(z, a) {
  const texte = ["Bonjour,", "", `Je pense que notre site est concerné par ce problème : ${a.titre}.`, a.quoi, "", `Points à vérifier : ${a.dev}`, "", "Pouvez-vous regarder et me répondre rapidement ? Merci."].join("\n");
  z.replaceChildren(
    el("div", { class: "entete fixe" }, el("div", {}, el("a", { class: "retour", href: "#/guides" }, icone("gauche"), "Tous les guides"), el("h1", {}, a.titre), el("p", { class: "doux" }, a.quoi))),
    el("div", { class: "grille" },
      carte("À faire maintenant", etapes(...a.urgence), "large"),
      carte("Comment le reconnaître", el("ul", { class: "chez" }, a.signes.map(t => el("li", {}, t)))),
      carte("Pour que cela n'arrive plus", el("ul", { class: "chez" }, a.eviter.map(t => el("li", {}, t)))),
      carte("Ce que Monitor voit", [badge(TONS[a.vu[0]], VU[a.vu[0]]), el("p", { class: "vu" }, a.vu[1])], "large"),
      carte("Message pour votre développeur", blocDeveloppeur(texte, a.titre), "large")));
  return () => {};
}

export function monter(z, id) {
  if (id && ATTAQUES[id]) return fiche(z, ATTAQUES[id]);
  const liste = el("div", { class: "pile" });
  const champ = el("input", { type: "search", value: cherche, placeholder: "Décrivez le problème : site lent, faux e-mails, virus…", "aria-label": "Chercher un guide", oninput: () => { cherche = champ.value; dessiner(); } });
  function dessiner() {
    const mots = simple(cherche).split(/\s+/).map(m => m.length > 3 ? m.replace(/[sx]$/, "") : m).filter(Boolean);
    const garde = a => { const t = simple([a.titre, a.quoi, a.mots, ...a.signes].join(" ")); return mots.every(m => t.includes(m)); };
    const vus = Object.entries(FAMILLES).map(([f, nom]) => [nom, Object.entries(ATTAQUES).filter(([, a]) => a.famille === f && garde(a))]).filter(([, l]) => l.length);
    liste.replaceChildren(...(vus.length ? vus.map(([nom, l]) => carte(nom, el("ul", { class: "fiches" }, l.map(([cle, a]) => el("li", {}, el("a", { href: `#/guides/${cle}` },
      el("strong", {}, a.titre), el("span", { class: "doux" }, a.quoi), badge(TONS[a.vu[0]], VU[a.vu[0]])))))))
      : [carte(null, vide("inconnu", "Aucun guide trouvé", "Essayez un autre mot, par exemple « lent », « e-mail » ou « paiement »."))]));
  }
  dessiner();
  z.replaceChildren(entete("Que faire si…", `${pluriel(Object.keys(ATTAQUES).length, "guide")} pour réagir aux attaques et aux failles les plus connues, étape par étape.`), el("div", { class: "recherche" }, champ), liste);
  return () => {};
}
