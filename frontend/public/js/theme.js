// Chargé avant l'affichage, pour éviter un éclair clair en mode sombre.
(() => {
  const choix = localStorage.getItem("theme");
  const sombre = choix ? choix === "sombre" : matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.dataset.theme = sombre ? "sombre" : "clair";
})();
