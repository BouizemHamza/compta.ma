import { FormEvent, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { useApp } from "../AppContext";
import { Field } from "../components/common";

interface RoleDef { code: string; label: string; permissions: string[]; }
interface UserRow {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  is_superuser: boolean;
  is_self: boolean;
  has_usable_password: boolean;
  last_login: string | null;
  date_joined: string;
  company_membership: { role: string; role_label: string; extra_permissions: string[] } | null;
  cabinet_membership: { role: string; role_label: string } | null;
  effective_permissions: string[];
  pending_invitation: { id: string; expires_at: string; role: string } | null;
}
interface AdminUsersData {
  company: { id: string; name: string };
  cabinet: { id: string; name: string } | null;
  can_manage_cabinet: boolean;
  roles: RoleDef[];
  all_permissions: string[];
  users: UserRow[];
}

const PERM_LABELS: Record<string, string> = {
  read: "Lecture",
  write: "Saisie d'écritures",
  validate: "Validation",
  close_period: "Clôture d'exercice",
  manage_master_data: "Données de base",
  payroll: "Accès Paie",
  upload: "Dépôt INEO",
  manage_users: "Utilisateurs & rôles",
};

export default function Utilisateurs() {
  const { company, can } = useApp();
  const allowed = can("manage_users");
  const [data, setData] = useState<AdminUsersData | null>(null);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const [lastInviteLink, setLastInviteLink] = useState("");
  const [busy, setBusy] = useState(false);

  // Invite form state
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [scope, setScope] = useState<"COMPANY" | "CABINET">("COMPANY");
  const [role, setRole] = useState("COLLABORATEUR");
  const [extras, setExtras] = useState<string[]>([]);

  // Inline editing state
  const [editing, setEditing] = useState<{
    user: UserRow;
    scope: "COMPANY" | "CABINET";
    role: string;
    extras: string[];
  } | null>(null);

  const load = useCallback(async () => {
    if (!company || !allowed) return;
    setError("");
    try {
      const res = await api<AdminUsersData>(`/companies/${company.id}/admin/users/`);
      setData(res);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [company, allowed]);

  useEffect(() => { load(); }, [load]);

  if (!allowed) {
    return (
      <div>
        <h1>Utilisateurs &amp; rôles</h1>
        <div className="error" role="alert" data-testid="users-forbidden">
          Accès refusé : la permission « manage_users » est requise pour administrer les utilisateurs et les rôles.
        </div>
      </div>
    );
  }

  function toggleExtra(list: string[], perm: string): string[] {
    return list.includes(perm) ? list.filter((p) => p !== perm) : [...list, perm].sort();
  }

  async function onInvite(e: FormEvent) {
    e.preventDefault();
    if (!company) return;
    setBusy(true); setError(""); setMsg(""); setLastInviteLink("");
    try {
      const res = await api<{ email: string; created: boolean; invite_path: string | null }>(
        `/companies/${company.id}/admin/users/invite/`,
        {
          method: "POST",
          body: {
            email,
            full_name: fullName,
            scope,
            role,
            extra_permissions: scope === "COMPANY" ? extras : [],
          },
        }
      );
      setMsg(res.created ? `Invitation envoyée à ${res.email}.` : `Rôle mis à jour pour ${res.email}.`);
      if (res.invite_path) setLastInviteLink(res.invite_path);
      setEmail(""); setFullName(""); setExtras([]);
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function saveMembership(e: FormEvent) {
    e.preventDefault();
    if (!company || !editing) return;
    setBusy(true); setError(""); setMsg("");
    try {
      await api(`/companies/${company.id}/admin/users/${editing.user.id}/membership/`, {
        method: "PUT",
        body: {
          scope: editing.scope,
          role: editing.role,
          extra_permissions: editing.scope === "COMPANY" ? editing.extras : [],
        },
      });
      setMsg(`Rôle ${editing.scope === "CABINET" ? "cabinet" : "société"} mis à jour pour ${editing.user.email}.`);
      setEditing(null);
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function removeMembership(u: UserRow, sc: "COMPANY" | "CABINET") {
    if (!company) return;
    setBusy(true); setError(""); setMsg("");
    try {
      await api(`/companies/${company.id}/admin/users/${u.id}/membership/`, {
        method: "PUT",
        body: { scope: sc, remove: true },
      });
      setMsg(`Accès ${sc === "CABINET" ? "cabinet" : "société"} retiré pour ${u.email}.`);
      setEditing(null);
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function toggleActive(u: UserRow) {
    if (!company) return;
    setBusy(true); setError(""); setMsg("");
    try {
      const next = !u.is_active;
      await api(`/companies/${company.id}/admin/users/${u.id}/active/`, {
        method: "POST",
        body: { is_active: next },
      });
      setMsg(next ? `Utilisateur ${u.email} réactivé.` : `Utilisateur ${u.email} désactivé (session bloquée).`);
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function resendInvite(u: UserRow) {
    if (!company) return;
    setBusy(true); setError(""); setMsg(""); setLastInviteLink("");
    try {
      const res = await api<{ email: string; invite_path: string }>(
        `/companies/${company.id}/admin/users/${u.id}/resend-invite/`,
        { method: "POST", body: {} }
      );
      setMsg(`Nouvelle invitation envoyée à ${res.email}.`);
      setLastInviteLink(res.invite_path);
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const availableRoles = (data?.roles ?? []).filter((r) => data?.can_manage_cabinet || r.code !== "SUPER_ADMIN");
  const assignableExtras = (data?.all_permissions ?? []).filter((p) => data?.can_manage_cabinet || p !== "manage_users");

  return (
    <div data-testid="users-admin-page">
      <h1>Utilisateurs &amp; rôles</h1>
      <p className="muted">
        Dossier : <strong>{data?.company.name ?? company?.name}</strong>
        {data?.cabinet && <> · Cabinet : <strong>{data.cabinet.name}</strong></>}
      </p>

      {error && <div className="error" role="alert">{error}</div>}
      {msg && <div className="ok" role="status">{msg}</div>}
      {lastInviteLink && (
        <div className="card" data-testid="invite-link-box" style={{ marginBottom: 16 }}>
          <strong>Lien d'activation (valide 72 h) :</strong>{" "}
          <code data-testid="invite-link-path">{lastInviteLink}</code>
        </div>
      )}

      <form className="card" onSubmit={onInvite} style={{ marginBottom: 16 }} data-testid="invite-form">
        <h3>Inviter un utilisateur ou attribuer un rôle</h3>
        <div className="grid2">
          <Field label="Email">
            <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} data-testid="invite-email" />
          </Field>
          <Field label="Nom complet">
            <input value={fullName} onChange={(e) => setFullName(e.target.value)} data-testid="invite-name" />
          </Field>
          <Field label="Portée">
            <select value={scope} onChange={(e) => setScope(e.target.value as "COMPANY" | "CABINET")} data-testid="invite-scope">
              <option value="COMPANY">Société ({data?.company.name ?? company?.name})</option>
              {data?.cabinet && data.can_manage_cabinet && (
                <option value="CABINET">Cabinet ({data.cabinet.name} — tous les dossiers)</option>
              )}
            </select>
          </Field>
          <Field label="Rôle">
            <select value={role} onChange={(e) => setRole(e.target.value)} data-testid="invite-role">
              {availableRoles.map((r) => <option key={r.code} value={r.code}>{r.label}</option>)}
            </select>
          </Field>
        </div>

        {scope === "COMPANY" && assignableExtras.length > 0 && (
          <div className="perm-section">
            <div className="perm-section-title">Droits supplémentaires (optionnel, ex. accès Paie pour un collaborateur)</div>
            <div className="perm-grid">
              {assignableExtras.map((p) => (
                <label key={p} className="perm-chip">
                  <input type="checkbox" checked={extras.includes(p)} onChange={() => setExtras(toggleExtra(extras, p))} />
                  <span className="perm-chip-body">
                    <span className="perm-chip-label">{PERM_LABELS[p] ?? p}</span>
                    <span className="perm-chip-code">{p}</span>
                  </span>
                </label>
              ))}
            </div>
          </div>
        )}

        <button className="primary" type="submit" disabled={busy} data-testid="invite-submit">
          Inviter / attribuer
        </button>
      </form>

      {editing && (
        <form className="card" onSubmit={saveMembership} style={{ marginBottom: 16 }} data-testid="edit-role-form">
          <h3>Modifier le rôle ({editing.scope === "CABINET" ? "Cabinet" : "Société"}) — {editing.user.email}</h3>
          <div className="grid2">
            <Field label="Rôle">
              <select value={editing.role} onChange={(e) => setEditing({ ...editing, role: e.target.value })} data-testid="edit-role-select">
                {availableRoles.map((r) => <option key={r.code} value={r.code}>{r.label}</option>)}
              </select>
            </Field>
          </div>
          {editing.scope === "COMPANY" && (
            <div className="perm-section">
              <div className="perm-section-title">Droits supplémentaires</div>
              <div className="perm-grid">
                {assignableExtras.map((p) => (
                  <label key={p} className="perm-chip">
                    <input
                      type="checkbox"
                      checked={editing.extras.includes(p)}
                      onChange={() => setEditing({ ...editing, extras: toggleExtra(editing.extras, p) })}
                    />
                    <span className="perm-chip-body">
                      <span className="perm-chip-label">{PERM_LABELS[p] ?? p}</span>
                      <span className="perm-chip-code">{p}</span>
                    </span>
                  </label>
                ))}
              </div>
            </div>
          )}
          <div className="toolbar">
            <button className="primary" type="submit" disabled={busy} data-testid="edit-role-save">Enregistrer</button>
            <button type="button" onClick={() => setEditing(null)}>Annuler</button>
            <button type="button" className="danger" onClick={() => removeMembership(editing.user, editing.scope)} data-testid="edit-role-remove">
              Retirer ce rôle
            </button>
          </div>
        </form>
      )}

      <table className="table" data-testid="users-table">
        <thead>
          <tr>
            <th>Utilisateur</th>
            <th>Statut</th>
            <th>Rôle cabinet</th>
            <th>Rôle société</th>
            <th>Droits effectifs</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {(data?.users ?? []).map((u) => (
            <tr key={u.id} data-testid={`user-row-${u.email}`}>
              <td>
                <strong>{u.email}</strong>
                {u.full_name && <div className="muted">{u.full_name}</div>}
                {u.is_self && <span className="badge">Vous</span>}
              </td>
              <td>
                {!u.is_active ? (
                  <span className="badge danger">Désactivé</span>
                ) : !u.has_usable_password ? (
                  <span className="badge">Invitation en attente</span>
                ) : (
                  <span className="badge ok">Actif</span>
                )}
              </td>
              <td>
                {u.cabinet_membership ? u.cabinet_membership.role_label : <span className="muted">—</span>}
                {data?.cabinet && data.can_manage_cabinet && !u.is_superuser && (
                  <div>
                    <button
                      type="button"
                      className="link"
                      onClick={() => setEditing({
                        user: u, scope: "CABINET",
                        role: u.cabinet_membership?.role ?? "COLLABORATEUR", extras: [],
                      })}
                      data-testid={`edit-cab-${u.email}`}
                    >
                      {u.cabinet_membership ? "Modifier" : "+ Rôle cabinet"}
                    </button>
                  </div>
                )}
              </td>
              <td>
                {u.company_membership ? (
                  <>
                    {u.company_membership.role_label}
                    {u.company_membership.extra_permissions.length > 0 && (
                      <div className="muted">+ {u.company_membership.extra_permissions.join(", ")}</div>
                    )}
                  </>
                ) : <span className="muted">—</span>}
                {!u.is_superuser && (
                  <div>
                    <button
                      type="button"
                      className="link"
                      onClick={() => setEditing({
                        user: u, scope: "COMPANY",
                        role: u.company_membership?.role ?? "COLLABORATEUR",
                        extras: u.company_membership?.extra_permissions ?? [],
                      })}
                      data-testid={`edit-co-${u.email}`}
                    >
                      {u.company_membership ? "Modifier" : "+ Rôle société"}
                    </button>
                  </div>
                )}
              </td>
              <td>
                <span className="muted" style={{ fontSize: 12 }}>{u.effective_permissions.join(", ") || "—"}</span>
              </td>
              <td>
                <div className="toolbar">
                  {!u.has_usable_password && u.is_active && (
                    <button type="button" onClick={() => resendInvite(u)} disabled={busy} data-testid={`resend-${u.email}`}>
                      Renvoyer
                    </button>
                  )}
                  {!u.is_self && !u.is_superuser && (
                    <button
                      type="button"
                      className={u.is_active ? "danger" : ""}
                      onClick={() => toggleActive(u)}
                      disabled={busy}
                      data-testid={`toggle-active-${u.email}`}
                    >
                      {u.is_active ? "Désactiver" : "Réactiver"}
                    </button>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
