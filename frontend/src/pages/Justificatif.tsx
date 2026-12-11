import { useState } from "react";
import ReportView from "../components/ReportView";
import { api } from "../api";
import { useApp } from "../AppContext";
import { useFetch } from "../lib/useFetch";
import type { ThirdParty } from "../types";

const today = () => new Date().toISOString().slice(0, 10);

export default function Justificatif() {
  const { company } = useApp();
  const [by, setBy] = useState<"account" | "tiers">("tiers");
  const [account, setAccount] = useState("");
  const [tp, setTp] = useState("");
  const [asOf, setAsOf] = useState(today());
  const tiers = useFetch(() => (company ? api<ThirdParty[]>(`/companies/${company.id}/third-parties/`) : Promise.resolve([])), [company?.id]);
  const ready = !!asOf && (by === "account" ? account.length >= 4 : !!tp);
  return (
    <div>
      <h2>Justificatif de solde</h2>
      <p className="muted small">Les écritures non lettrées qui composent le solde d'un compte ou d'un tiers.</p>
      <div className="toolbar">
        <label>Par
          <select value={by} onChange={(e) => setBy(e.target.value as "account" | "tiers")}>
            <option value="tiers">Tiers</option><option value="account">Compte</option>
          </select>
        </label>
        {by === "account" ? (
          <label>Compte<input value={account} onChange={(e) => setAccount(e.target.value.trim())} size={10} data-testid="ju-account" /></label>
        ) : (
          <label>Tiers
            <select value={tp} onChange={(e) => setTp(e.target.value)} data-testid="ju-tiers">
              <option value="">— choisir —</option>
              {(tiers.data ?? []).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          </label>
        )}
        <label>Arrêté au<input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} /></label>
      </div>
      {!ready && <p className="muted">Choisissez un {by === "account" ? "compte (4 chiffres au moins)" : "tiers"}.</p>}
      <ReportView path="justificatif" ready={ready} params={{ as_of: asOf, account: by === "account" ? account : "", third_party: by === "tiers" ? tp : "" }} />
    </div>
  );
}
