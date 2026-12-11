import { useState } from "react";
import ReportView from "../components/ReportView";

export default function EtatIce() {
  const [kind, setKind] = useState<"VENTES" | "ACHATS">("VENTES");
  return (
    <div>
      <h2>État des ventes / achats par ICE</h2>
      <p className="muted small">Synthèse annuelle calculée à partir des données TVA (module TVA, étape 6) selon le régime de la société.</p>
      <div className="tabs">
        <button className={kind === "VENTES" ? "active" : ""} onClick={() => setKind("VENTES")} data-testid="ice-ventes">Ventes</button>
        <button className={kind === "ACHATS" ? "active" : ""} onClick={() => setKind("ACHATS")} data-testid="ice-achats">Achats</button>
      </div>
      <ReportView path="statements/ice-summary" params={{ kind }} absolute />
    </div>
  );
}
