// ONE application: every module is a section of the same navigation.
export interface NavItem { label: string; to: string; soon?: boolean; planned?: string[] }
export interface NavSection { title: string; items: NavItem[] }

export const NAV: NavSection[] = [
  { title: "Accueil", items: [{ label: "Tableau de bord", to: "/" }, { label: "Vue cabinet", to: "/cabinet" }] },
  {
    title: "Comptabilité",
    items: [
      { label: "Saisie des écritures", to: "/compta/saisie" },
      { label: "Écritures", to: "/compta/ecritures" },
      { label: "Balance générale", to: "/compta/balance" },
      { label: "Grand livre", to: "/compta/grand-livre" },
      { label: "Journaux", to: "/compta/journaux" },
      { label: "Balance âgée", to: "/compta/balance-agee" },
      { label: "Justificatif de solde", to: "/compta/justificatif" },
      { label: "Lettrage", to: "/compta/lettrage" },
      { label: "Rapprochement bancaire", to: "/compta/rapprochement" },
      { label: "Immobilisations", to: "/compta/immobilisations" },
      { label: "Analytique", to: "/compta/analytique" },
      { label: "Devises & réévaluation", to: "/compta/devises" },
    ],
  },
  {
    title: "Paramètres",
    items: [
      { label: "Société", to: "/parametres/societe" },
      { label: "Exercices", to: "/parametres/exercices" },
      { label: "Plan comptable", to: "/parametres/plan-comptable" },
      { label: "Tiers", to: "/parametres/tiers" },
      { label: "Journaux", to: "/parametres/journaux" },
      { label: "Codes TVA", to: "/parametres/codes-tva" },
      { label: "Paramètres comptables", to: "/parametres/comptabilite" },
      { label: "Utilisateurs & rôles", to: "/parametres/utilisateurs" },
      { label: "Sécurité & 2FA", to: "/parametres/securite" },
      { label: "Sauvegarde & restauration", to: "/parametres/sauvegarde" },
    ],
  },
  {
    title: "TVA",
    items: [{ label: "Déclarations TVA", to: "/tva/declarations" },
           { label: "Factures (TVA seule)", to: "/tva/factures" },
           { label: "Paramètres TVA", to: "/tva/parametres" }],
  },
  {
    title: "États financiers",
    items: [
      { label: "Bilan", to: "/etats/bilan" },
      { label: "CPC", to: "/etats/cpc" },
      { label: "ESG", to: "/etats/esg" },
      { label: "Tableau de financement", to: "/etats/tfr" },
      { label: "Résultat fiscal", to: "/etats/resultat-fiscal" },
      { label: "État ventes / achats (ICE)", to: "/etats/ice" },
      { label: "Modèles d'états", to: "/etats/modeles" },
    ],
  },
  {
    title: "Paie",
    items: [
      { label: "Salariés", to: "/paie/salaries" },
      { label: "Variables & calcul", to: "/paie/calcul" },
      { label: "Bulletins", to: "/paie/bulletins" },
      { label: "Paramètres légaux", to: "/paie/parametres" },
    ],
  },
  {
    title: "INEO",
    items: [
      { label: "Boîte de réception", to: "/ineo/boite" },
      { label: "Pièces en attente", to: "/ineo/attente" },
      { label: "Paramètres INEO", to: "/ineo/parametres" },
    ],
  },
];
