// Description du projet Railway : `railway config plan` montre ce qui changerait, `railway config apply` l'applique.
// Les secrets se saisissent dans Railway, jamais ici : ce dépôt est public.
import { defineRailway, github, project, service, volume } from "railway/iac";

const DEPOT = "SotissiRZ/Monitor";
const REGION = "europe-west4"; // Pays-Bas

export default defineRailway(() => {
  const donnees = volume("donnees", { region: REGION, sizeMB: 1024 });

  const backend = service("backend", {
    source: github(DEPOT, { branch: "main", rootDirectory: "backend" }),
    build: { builder: "DOCKERFILE", dockerfilePath: "Dockerfile", watchPatterns: ["/backend/**"] },
    replicas: { [REGION]: 1 }, // jamais deux : les alertes partiraient en double
    healthcheck: "/sante",
    healthcheckTimeout: 60,
    volumeMounts: { "/data": { ...donnees, backupSchedules: ["DAILY", "WEEKLY"] } },
    env: {
      PORT: "8000",
      ADRESSE_PUBLIQUE: "https://${{frontend.RAILWAY_PUBLIC_DOMAIN}}",
    },
  });

  const frontend = service("frontend", {
    source: github(DEPOT, { branch: "main", rootDirectory: "frontend" }),
    build: { builder: "DOCKERFILE", dockerfilePath: "Dockerfile", watchPatterns: ["/frontend/**"] },
    replicas: { [REGION]: 1 },
    healthcheck: "/",
    healthcheckTimeout: 60,
    env: {
      PORT: "8080",
      BACKEND_URL: "http://${{backend.RAILWAY_PRIVATE_DOMAIN}}:8000",
    },
  });

  return project("monitor", {
    resources: [donnees, backend, frontend],
    variables: {
      ignore: ["RAILWAY_*", "backend/MOT_DE_PASSE", "backend/COMPTE_ADMIN", "backend/BREVO_API_KEY", "backend/ALERTE_EMAIL_DE", "backend/SIGNE_DE_VIE_URL"],
    },
  });
});
