// Premier pas d'un compte sans site : une seule chose à faire, directement sur la page.
import { carte, entete } from "../composants.js";
import { el } from "../dom.js";
import { etat } from "../etat.js";
import { ajouterSite } from "../fiche.js";
import { icone } from "../icones.js";

export function bienvenue(z) {
  const { compte, email } = etat.donnees;
  const nom = el("input", { id: "b-nom", required: true, maxlength: 60, placeholder: "Ma boutique" });
  const adresse = el("input", { id: "b-site", required: true, inputmode: "url", autocapitalize: "off", spellcheck: "false", placeholder: "www.ma-boutique.com" });
  const erreur = el("p", { class: "erreur", role: "alert" }), valider = el("button", { class: "principal" }, icone("plus"), "Surveiller mon site");
  const quandMeme = el("button", { type: "button", hidden: true, onclick: () => envoi(true) }, "Ajouter quand même");

  async function envoi(forcer) {
    valider.disabled = quandMeme.disabled = true;
    erreur.textContent = "";
    valider.lastChild.textContent = "Vérification…";
    try { await ajouterSite(nom.value, adresse.value, forcer); } catch (e) {
      erreur.textContent = e.message;
      quandMeme.hidden = e.statut !== 409;
    } finally {
      valider.disabled = quandMeme.disabled = false;
      valider.lastChild.textContent = "Surveiller mon site";
    }
  }

  const etape = (ico, titre, texte) => el("li", {}, el("span", { class: "ico-carre" }, icone(ico)), el("div", {}, el("strong", {}, titre), el("p", { class: "doux" }, texte)));
  z.replaceChildren(entete(compte.prenom ? `Bienvenue, ${compte.prenom}` : "Bienvenue", "Il ne reste qu'à ajouter votre site."),
    el("div", { class: "bienvenue" },
      carte("Ajoutez votre premier site", el("form", { onsubmit: ev => { ev.preventDefault(); envoi(false); } },
        el("label", { for: "b-site" }, "Adresse du site"), adresse,
        el("label", { for: "b-nom" }, "Nom à afficher"), nom,
        el("div", { class: "groupe" }, valider, quandMeme), erreur,
        el("p", { class: "doux" }, "Rien à installer sur votre site."))),
      carte("Ce qui se passe ensuite", el("ul", {},
        etape("horloge", "Dans une minute", "La première vérification s'affiche ici, puis une nouvelle chaque minute."),
        etape("securite", "Dans quelques minutes", "Vous voyez la note de protection du site et ce qu'il faut corriger."),
        etape("courrier", "En cas de problème", email ? "Vous recevez un e-mail qui dit quoi faire." : "Il s'affiche ici, avec ce qu'il faut faire.")))));
  return () => {};
}
