// Fenêtre d'ajout et de modification d'un site.
import { envoyer } from "./api.js";
import { $ } from "./dom.js";

let site = null, apres = () => {};

export function ouvrirFiche(p) {
  site = p;
  const { site: s, api: a, stats } = p?.reglages || {};
  $("d-titre").textContent = p ? `Modifier ${p.nom}` : "Ajouter un site";
  $("f-valider").textContent = p ? "Enregistrer" : "Ajouter";
  $("f-nom").value = p?.nom || "";
  $("f-site").value = s?.url || "";
  $("f-attendu-site").value = s?.attendu || "";
  $("f-api").value = a?.url || "";
  $("f-attendu-api").value = a?.attendu || "";
  $("f-jeton").value = "";
  $("f-jeton").placeholder = p?.railway ? "Enregistré. Laisser vide pour le garder." : "";
  $("f-stats").value = stats || "";
  $("f-cle-stats").value = "";
  $("f-cle-stats").placeholder = stats ? "Enregistrée. Laisser vide pour la garder." : "";
  $("f-retirer").checked = false;
  $("f-retirer-ligne").hidden = !p?.railway;
  $("f-supprimer").hidden = !p;
  $("f-forcer").hidden = true;
  $("f-erreur").textContent = "";
  $("f-options").open = Boolean(p);
  $("dialogue").showModal();
}

async function executer(action, attente) {
  const boutons = [...$("fiche").querySelectorAll("button")], valider = $("f-valider"), libelle = valider.textContent;
  boutons.forEach(b => { b.disabled = true; });
  valider.textContent = attente;
  $("f-erreur").textContent = "";
  $("f-forcer").hidden = true;
  try {
    const resultat = await action();
    $("dialogue").close();
    apres(resultat.id ?? null);
  } catch (e) {
    $("f-erreur").textContent = e.message;
    $("f-forcer").hidden = e.statut !== 409;
  } finally {
    boutons.forEach(b => { b.disabled = false; });
    valider.textContent = libelle;
  }
}

function enregistrer(forcer) {
  const corps = {
    nom: $("f-nom").value, site: $("f-site").value, attendu_site: $("f-attendu-site").value,
    api: $("f-api").value, attendu_api: $("f-attendu-api").value,
    jeton: $("f-jeton").value, retirer_jeton: $("f-retirer").checked, forcer,
    stats: $("f-stats").value, cle_stats: $("f-cle-stats").value,
  };
  return executer(() => envoyer(site ? "PUT" : "POST", `/api/plateformes${site ? `/${site.id}` : ""}`, corps), "Vérification…");
}

export function brancherFiche(rappel) {
  apres = rappel;
  $("fiche").addEventListener("submit", ev => { ev.preventDefault(); enregistrer(false); });
  $("f-forcer").addEventListener("click", () => enregistrer(true));
  $("f-annuler").addEventListener("click", () => $("dialogue").close());
  $("f-supprimer").addEventListener("click", () => {
    if (confirm(`Supprimer ${site.nom} et tout son historique ? Cette action est définitive.`))
      executer(() => envoyer("DELETE", `/api/plateformes/${site.id}`), "Suppression…");
  });
}
