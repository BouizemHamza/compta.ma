import { Navigate, Route, Routes } from "react-router-dom";
import { useApp } from "./AppContext";
import Layout from "./Layout";
import Login from "./pages/Login";
import AdminSetup from "./pages/AdminSetup";
import Home from "./pages/Home";
import CabinetDashboard from "./pages/CabinetDashboard";
import Saisie from "./pages/Saisie";
import Entries from "./pages/Entries";
import Balance from "./pages/Balance";
import Societe from "./pages/Societe";
import Exercices from "./pages/Exercices";
import PlanComptable from "./pages/PlanComptable";
import Tiers from "./pages/Tiers";
import Journaux from "./pages/Journaux";
import CodesTva from "./pages/CodesTva";
import ParametresCompta from "./pages/ParametresCompta";
import GrandLivre from "./pages/GrandLivre";
import JournauxEtats from "./pages/Journaux2";
import BalanceAgee from "./pages/BalanceAgee";
import Justificatif from "./pages/Justificatif";
import Immobilisations from "./pages/Immobilisations";
import TvaDeclarations from "./pages/TvaDeclarations";
import TvaFactures from "./pages/TvaFactures";
import TvaParametres from "./pages/TvaParametres";
import Lettrage from "./pages/Lettrage";
import Rapprochement from "./pages/Rapprochement";
import Analytique from "./pages/Analytique";
import Devises from "./pages/Devises";
import EtatsFinanciers from "./pages/EtatsFinanciers";
import ResultatFiscal from "./pages/ResultatFiscal";
import ModelesEtats from "./pages/ModelesEtats";
import EtatIce from "./pages/EtatIce";
import PaieSalaries from "./pages/PaieSalaries";
import PaieCalcul from "./pages/PaieCalcul";
import PaieBulletins from "./pages/PaieBulletins";
import PaieParametres from "./pages/PaieParametres";
import ClientPortal from "./pages/ClientPortal";
import IneoInbox from "./pages/IneoInbox";
import IneoTraitement from "./pages/IneoTraitement";
import IneoAttente from "./pages/IneoAttente";
import IneoParametres from "./pages/IneoParametres";
import Utilisateurs from "./pages/Utilisateurs";
import Securite from "./pages/Securite";
import Sauvegarde from "./pages/Sauvegarde";
import DesktopSetup from "./pages/DesktopSetup";
import LicenseSettings from "./pages/LicenseSettings";
import AcceptInvite from "./pages/AcceptInvite";
import ComingSoon from "./pages/ComingSoon";
import { useDesktop } from "./components/DesktopGate";
import { isPortalOnly } from "./lib/ineo";
import { NAV } from "./nav";

export default function App() {
  const { user, ready, needsSetup, company } = useApp();
  const { config, applyConfig } = useDesktop();
  if (!ready) return <div className="center muted">Chargement…</div>;
  if (!user) {
    return (
      <Routes>
        <Route path="/accepter-invitation" element={<AcceptInvite />} />
        <Route path="*" element={needsSetup ? <AdminSetup /> : <Login />} />
      </Routes>
    );
  }
  // Simplified client portal layout for CLIENT_USER (only 'upload', no accounting nav)
  if (company && isPortalOnly(company.permissions)) return <ClientPortal />;
  const soon = NAV.flatMap((s) => s.items).filter((i) => i.soon);
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Home />} />
        <Route path="cabinet" element={<CabinetDashboard />} />
        <Route path="compta/saisie" element={<Saisie />} />
        <Route path="compta/ecritures" element={<Entries />} />
        <Route path="compta/balance" element={<Balance />} />
        <Route path="compta/grand-livre" element={<GrandLivre />} />
        <Route path="compta/journaux" element={<JournauxEtats />} />
        <Route path="compta/balance-agee" element={<BalanceAgee />} />
        <Route path="compta/justificatif" element={<Justificatif />} />
        <Route path="compta/immobilisations" element={<Immobilisations />} />
        <Route path="tva/declarations" element={<TvaDeclarations />} />
        <Route path="tva/factures" element={<TvaFactures />} />
        <Route path="tva/parametres" element={<TvaParametres />} />
        <Route path="etats/resultat-fiscal" element={<ResultatFiscal />} />
        <Route path="etats/ice" element={<EtatIce />} />
        <Route path="etats/modeles" element={<ModelesEtats />} />
        <Route path="etats/:kind" element={<EtatsFinanciers />} />
        <Route path="paie/salaries" element={<PaieSalaries />} />
        <Route path="paie/calcul" element={<PaieCalcul />} />
        <Route path="paie/bulletins" element={<PaieBulletins />} />
        <Route path="paie/parametres" element={<PaieParametres />} />
        <Route path="ineo/boite" element={<IneoInbox />} />
        <Route path="ineo/traitement/:docId" element={<IneoTraitement />} />
        <Route path="ineo/attente" element={<IneoAttente />} />
        <Route path="ineo/parametres" element={<IneoParametres />} />
        <Route path="compta/lettrage" element={<Lettrage />} />
        <Route path="compta/rapprochement" element={<Rapprochement />} />
        <Route path="compta/analytique" element={<Analytique />} />
        <Route path="compta/devises" element={<Devises />} />
        <Route path="parametres/societe" element={<Societe />} />
        <Route path="parametres/exercices" element={<Exercices />} />
        <Route path="parametres/plan-comptable" element={<PlanComptable />} />
        <Route path="parametres/tiers" element={<Tiers />} />
        <Route path="parametres/journaux" element={<Journaux />} />
        <Route path="parametres/codes-tva" element={<CodesTva />} />
        <Route path="parametres/comptabilite" element={<ParametresCompta />} />
        <Route path="parametres/utilisateurs" element={<Utilisateurs />} />
        <Route path="parametres/securite" element={<Securite />} />
        <Route path="parametres/sauvegarde" element={<Sauvegarde />} />
        <Route path="parametres/connexion" element={<DesktopSetup initialConfig={config} onConfigured={applyConfig} />} />
        <Route path="parametres/licence" element={<LicenseSettings />} />
        {soon.map((i) => <Route key={i.to} path={i.to.slice(1)} element={<ComingSoon item={i} />} />)}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
