import type { NavItem } from "../nav";

export default function ComingSoon({ item }: { item: NavItem }) {
  return (
    <div className="card">
      <h2>{item.label} <span className="soon">bientôt disponible</span></h2>
      <p className="muted">Ce module fera partie de la même application (même société, même exercice, même grand livre). Prévu :</p>
      <ul>{item.planned?.map((p) => <li key={p}>{p}</li>)}</ul>
    </div>
  );
}
