import { Link } from "react-router-dom";
import { api } from "../api";
import { useApp } from "../AppContext";
import { useFetch } from "../lib/useFetch";

interface PendingRow { company_id: string; company_name: string; ice: string; received: number; in_treatment: number; pending: number }

export default function IneoAttente() {
  const { setCompanyId } = useApp();
  const list = useFetch(() => api<PendingRow[]>("/ineo/pending/"), []);
  return (
    <div>
      <h2>INEO — Pièces en attente (tableau de bord cabinet)</h2>
      <p className="muted small">Vue consolidée des pièces reçues ou en cours de traitement sur tous les dossiers clients accessibles.</p>
      {list.error && <div className="error">{list.error}</div>}
      <table className="grid" data-testid="ineo-pending">
        <thead><tr><th>Société</th><th>ICE</th><th className="num">Reçues</th><th className="num">En traitement</th><th className="num">Total en attente</th><th></th></tr></thead>
        <tbody>
          {(list.data ?? []).map((r) => (
            <tr key={r.company_id}>
              <td><b>{r.company_name}</b></td><td>{r.ice}</td>
              <td className="num">{r.received}</td><td className="num">{r.in_treatment}</td><td className="num"><b>{r.pending}</b></td>
              <td><Link className="btn" to="/ineo/boite" onClick={() => setCompanyId(r.company_id)}>Ouvrir la boîte</Link></td>
            </tr>
          ))}
          {!list.data?.length && <tr><td colSpan={6} className="muted">Aucune société accessible.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}
