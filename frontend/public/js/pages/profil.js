// Profil : identité, entreprise, mot de passe, suppression. Les formulaires ne sont jamais redessinés, pour garder la saisie.
import { api, envoyer } from "../api.js";
import { annoncer, avatar, carte, entete, motDePasse } from "../composants.js";
import { el } from "../dom.js";
import { etat } from "../etat.js";

const champ = (nom, attrs, aide) => { const id = `profil-${attrs.name}`;
  return el("div", {}, el("label", { for: id }, nom), attrs.type === "password" ? motDePasse({ ...attrs, id }) : el("input", { maxlength: 100, ...attrs, id }), aide && el("small", { class: "doux" }, aide)); };

function formulaire(champs, bouton, action, danger) {
  const erreur = el("p", { class: "erreur", role: "alert" }), valider = el("button", { class: danger ? "danger" : "principal" }, bouton);
  const f = el("form", { class: "champs", onsubmit: async ev => {
    ev.preventDefault(); valider.disabled = true; erreur.textContent = "";
    try { await action(Object.fromEntries(new FormData(f))); f.querySelectorAll(".secret input").forEach(i => { i.value = ""; }); } catch (e) { erreur.textContent = e.message; }
    valider.disabled = false;
  } }, champs, erreur, el("div", { class: "valider" }, valider));
  return f;
}

// Recadre en carré de 256 px. Redessiner l'image efface aussi le lieu et la date cachés dans la photo.
async function carre(fichier) {
  const image = await createImageBitmap(fichier).catch(() => { throw new Error("Cette image ne peut pas être lue. Choisissez une photo JPG ou PNG."); });
  const cote = Math.min(image.width, image.height), toile = el("canvas", { width: 256, height: 256 }), dessin = toile.getContext("2d");
  dessin.fillStyle = "#fff"; dessin.fillRect(0, 0, 256, 256); dessin.imageSmoothingQuality = "high";
  dessin.drawImage(image, (image.width - cote) / 2, (image.height - cote) / 3, cote, cote, 0, 0, 256, 256);  // un peu vers le haut : le visage y est
  return new Promise(ok => toile.toBlob(ok, "image/jpeg", .88));
}

function photo() {
  const rond = el("button", { class: "bouton-photo", type: "button", "aria-label": "Changer la photo", onclick: () => choix.click() });
  const choix = el("input", { type: "file", accept: "image/*", hidden: "", id: "profil-photo" }), erreur = el("p", { class: "erreur", role: "alert" });
  const changer = el("button", { type: "button", onclick: () => choix.click() }), retirer = el("button", { type: "button", onclick: () => agir(() => api("/api/compte/photo", { method: "DELETE" }), "Photo retirée.") }, "Retirer");
  const dessiner = () => {
    const c = etat.donnees.compte;
    rond.replaceChildren(avatar(c, "grand")); changer.textContent = c.photo ? "Changer la photo" : "Ajouter une photo"; retirer.hidden = !c.photo;
  };
  async function agir(action, message) {
    changer.disabled = retirer.disabled = true; erreur.textContent = "";
    try { await action(); await etat.recharger(); dessiner(); annoncer(message); } catch (e) { erreur.textContent = e.message; }
    changer.disabled = retirer.disabled = false;
  }
  choix.addEventListener("change", () => {
    const [fichier] = choix.files; choix.value = "";
    if (fichier) agir(async () => api("/api/compte/photo", { method: "PUT", headers: { "Content-Type": "image/jpeg" }, body: await carre(fichier) }), "Photo enregistrée.");
  });
  dessiner();
  return el("div", { class: "photo" }, rond, el("div", {}, el("div", { class: "photo-choix" }, changer, retirer), el("small", { class: "doux" }, "Visible par vous seul."), erreur), choix);
}

export function monter(z) {
  const c = etat.donnees.compte;
  const enregistrer = message => async v => { await envoyer("PUT", "/api/compte", v); annoncer(message); etat.recharger(); };
  z.replaceChildren(entete("Mon profil", "Votre photo, votre nom, votre entreprise et votre mot de passe."), el("div", { class: "profil" },
    carte("Qui êtes-vous ?", [photo(), formulaire([
      champ("Prénom", { name: "prenom", value: c.prenom || "", required: "", maxlength: 60, autocomplete: "given-name" }),
      champ("Nom", { name: "nom", value: c.nom || "", required: "", maxlength: 60, autocomplete: "family-name" }),
      el("div", {}, el("label", { for: "profil-email" }, "Adresse e-mail"), el("input", { id: "profil-email", value: c.email, readonly: "" }), el("small", { class: "doux" }, "Elle sert à vous connecter et à recevoir les alertes. Elle ne peut pas encore être changée ici.")),
    ], "Enregistrer", enregistrer("Profil enregistré."))]),
    carte("Votre entreprise", formulaire([
      champ("Nom de l'entreprise", { name: "entreprise", value: c.entreprise || "", autocomplete: "organization" }),
      champ("Comment vous joindre", { name: "contact", value: c.contact || "", placeholder: "Téléphone, WhatsApp ou e-mail" }, "Facultatif. Ces informations apparaissent sur les rapports que vous envoyez."),
    ], "Enregistrer", enregistrer("Entreprise enregistrée."))),
    carte("Changer de mot de passe", formulaire([
      champ("Mot de passe actuel", { name: "actuel", type: "password", autocomplete: "current-password" }),
      champ("Nouveau mot de passe", { name: "nouveau", type: "password", autocomplete: "new-password" }, "10 caractères au moins."),
      champ("Confirmation", { name: "confirme", type: "password", autocomplete: "new-password" }),
    ], "Changer", async ({ actuel, nouveau, confirme }) => {
      if (nouveau !== confirme) throw new Error("Les deux nouveaux mots de passe sont différents.");
      await envoyer("POST", "/api/compte/mot-de-passe", { actuel, nouveau }); annoncer("Mot de passe changé. Vos autres appareils sont déconnectés.");
    })),
    !c.admin && carte("Supprimer mon compte", el("details", {}, el("summary", {}, "Supprimer mon compte et tous mes sites"), formulaire([
      champ("Mot de passe actuel, pour confirmer", { name: "mot_de_passe", type: "password", autocomplete: "current-password" }),
    ], "Tout supprimer définitivement", async v => { await envoyer("POST", "/api/compte/supprimer", v); location.hash = "#/"; location.reload(); }, true)))));
  return () => {};
}
