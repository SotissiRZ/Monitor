import { el } from "./dom.js";

// Tracés dessinés sur une grille de 24, trait de 1,75.
const TRACES = {
  apercu: "M4 4h7v9H4zM13 4h7v5h-7zM13 11h7v9h-7zM4 15h7v5H4z",
  audience: "M9 5a3.500 3.500 0 100 7 3.500 3.500 0 000-7zM3 20c0-4 3-5.500 6-5.500s6 1.500 6 5.500M16 5.500a3.500 3.500 0 010 6M17.500 14.800c2 .7 3.500 2.200 3.500 5.200",
  incidents: "M12 4l9 16H3zM12 10v4M12 17v.01",
  securite: "M12 3l8 3v6c0 5-3.4 8-8 9-4.600-1-8-4-8-9V6zM8.500 12l2.500 2.500 4.500-5",
  reglages: "M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4",
  cloche: "M6 16.500V11a6 6 0 0112 0v5.500l1.500 2h-15zM10 21h4",
  menu: "M4 7h16M4 12h16M4 17h16",
  plus: "M12 5v14M5 12h14",
  soleil: "M12 8a4 4 0 100 8 4 4 0 000-8zM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.400 1.400M17.600 17.600L19 19M5 19l1.400-1.400M17.600 6.400L19 5",
  lune: "M20 14.500A8 8 0 019.500 4a8 8 0 1010.500 10.500z",
  sortie: "M14 4h5v16h-5M4 12h11M11 8l4 4-4 4",
  externe: "M14 5h5v5M19 5l-8 8M10 6H5v13h13v-5",
  crayon: "M4 20l1-4L16 5l3 3L8 19zM14 7l3 3",
  croix: "M7 7l10 10M17 7L7 17",
  bas: "M7 10l5 5 5-5",
  personne: "M12 4a4 4 0 100 8 4 4 0 000-8zM4 20.500c0-4 3.600-6 8-6s8 2 8 6",
  fleche: "M9 6l6 6-6 6",
  gauche: "M15 6l-6 6 6 6",
  retour: "M9 6L4 11l5 5M4 11h10a5 5 0 010 10h-3",
  telecharger: "M12 4v11M7 11l5 5 5-5M5 20h14",
  calendrier: "M4 6h16v14H4zM4 10h16M8 3v4M16 3v4",
  envoi: "M12 20V8M7 12l5-5 5 5M5 4h14",
  oeil: "M2.500 12S6 5.500 12 5.500 21.500 12 21.500 12 18 18.500 12 18.500 2.500 12 2.500 12zM12 9a3 3 0 100 6 3 3 0 000-6z",
  oeilBarre: "M2.500 12S6 5.500 12 5.500 21.500 12 21.500 12 18 18.500 12 18.500 2.500 12 2.500 12zM12 9a3 3 0 100 6 3 3 0 000-6zM4 4l16 16",
  horloge: "M12 4a8 8 0 100 16 8 8 0 000-16zM12 8v4l3 2",
  pouls: "M3 12h4l3-7 4 14 3-7h4",
  courrier: "M4 6h16v12H4zM4 7l8 6 8-6",
  cle: "M8 11a4 4 0 100 8 4 4 0 000-8zM11 12l8-8M16 7l3 3",
  aide: "M12 3.500a8.500 8.500 0 100 17 8.500 8.500 0 000-17zM9.500 9.500a2.500 2.500 0 114 2c-.9.6-1.500 1.100-1.500 2.200M12 16.500v.01",
  cadenas: "M6 11h12v9H6zM8.500 11V8a3.500 3.500 0 017 0v3",
  globe: "M12 4a8 8 0 100 16 8 8 0 000-16zM4 12h16M12 4c-5 5-5 11 0 16M12 4c5 5 5 11 0 16",
};

export const icone = nom => el("svg", { viewBox: "0 0 24 24", class: "ico", "aria-hidden": "true" }, el("path", { d: TRACES[nom] }));
