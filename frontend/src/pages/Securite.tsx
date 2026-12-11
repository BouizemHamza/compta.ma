import { FormEvent, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { Field } from "../components/common";

interface SecurityStatus {
  email: string;
  totp_enabled: boolean;
  totp_confirmed_at: string | null;
  idle_timeout_seconds: number;
  session_cookie_age: number;
  password_policy: string[];
}

export default function Securite() {
  const [st, setSt] = useState<SecurityStatus | null>(null);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  // Password change
  const [curPw, setCurPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [confirmPw, setConfirmPw] = useState("");

  // 2FA setup & disable
  const [setupData, setSetupData] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [totpCode, setTotpCode] = useState("");
  const [disablePw, setDisablePw] = useState("");
  const [disableCode, setDisableCode] = useState("");

  const load = useCallback(async () => {
    try {
      setSt(await api<SecurityStatus>("/auth/security/"));
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  async function onChangePassword(e: FormEvent) {
    e.preventDefault();
    setError(""); setMsg("");
    if (newPw !== confirmPw) {
      setError("Les deux nouveaux mots de passe ne correspondent pas.");
      return;
    }
    setBusy(true);
    try {
      await api("/auth/change-password/", { method: "POST", body: { current_password: curPw, new_password: newPw } });
      setMsg("Mot de passe modifié avec succès.");
      setCurPw(""); setNewPw(""); setConfirmPw("");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function start2fa() {
    setBusy(true); setError(""); setMsg("");
    try {
      const res = await api<{ secret: string; otpauth_uri: string }>("/auth/2fa/setup/", { method: "POST", body: {} });
      setSetupData(res);
      setTotpCode("");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function confirm2fa(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError(""); setMsg("");
    try {
      await api("/auth/2fa/confirm/", { method: "POST", body: { code: totpCode } });
      setSetupData(null);
      setTotpCode("");
      setMsg("Double authentification (TOTP) activée.");
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function disable2fa(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError(""); setMsg("");
    try {
      await api("/auth/2fa/disable/", { method: "POST", body: { password: disablePw, code: disableCode } });
      setDisablePw(""); setDisableCode("");
      setMsg("Double authentification (TOTP) désactivée.");
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div data-testid="security-page">
      <h1>Sécurité du compte &amp; 2FA</h1>
      {st && (
        <p className="muted">
          Compte : <strong>{st.email}</strong> · Déconnexion automatique après{" "}
          <strong>{Math.round(st.idle_timeout_seconds / 60)} min</strong> d'inactivité (max{" "}
          {Math.round(st.session_cookie_age / 3600)} h).
        </p>
      )}

      {error && <div className="error" role="alert">{error}</div>}
      {msg && <div className="ok" role="status">{msg}</div>}

      <div className="grid2" style={{ alignItems: "start" }}>
        <section className="card">
          <h3>Double authentification (TOTP)</h3>
          <p>
            Statut :{" "}
            {st?.totp_enabled ? (
              <span className="badge ok" data-testid="totp-status-badge">Activée</span>
            ) : (
              <span className="badge" data-testid="totp-status-badge">Désactivée</span>
            )}
          </p>

          {!st?.totp_enabled && !setupData && (
            <div>
              <p className="muted">
                Protégez votre compte avec une application d'authentification TOTP (Google Authenticator, FreeOTP, 1Password…).
              </p>
              <button type="button" className="primary" onClick={start2fa} disabled={busy} data-testid="totp-start-btn">
                Activer la 2FA (TOTP)
              </button>
            </div>
          )}

          {!st?.totp_enabled && setupData && (
            <form onSubmit={confirm2fa} data-testid="totp-setup-form">
              <p className="muted">Ajoutez cette clé secrète dans votre application d'authentification puis saisissez le code à 6 chiffres :</p>
              <div style={{ marginBottom: 8 }}>
                <strong>Clé secrète (Base32) :</strong>{" "}
                <code data-testid="totp-secret">{setupData.secret}</code>
              </div>
              <div style={{ marginBottom: 12, wordBreak: "break-all", fontSize: 12 }} className="muted">
                URI : <code>{setupData.otpauth_uri}</code>
              </div>
              <Field label="Code de confirmation (6 chiffres)">
                <input
                  inputMode="numeric"
                  maxLength={6}
                  required
                  value={totpCode}
                  onChange={(e) => setTotpCode(e.target.value)}
                  data-testid="totp-confirm-code"
                />
              </Field>
              <div className="toolbar">
                <button className="primary" type="submit" disabled={busy} data-testid="totp-confirm-btn">
                  Confirmer et activer
                </button>
                <button type="button" onClick={() => setSetupData(null)}>Annuler</button>
              </div>
            </form>
          )}

          {st?.totp_enabled && (
            <form onSubmit={disable2fa} data-testid="totp-disable-form">
              <p className="muted">Pour désactiver la 2FA, confirmez votre mot de passe et un code TOTP valide.</p>
              <Field label="Mot de passe actuel">
                <input type="password" required value={disablePw} onChange={(e) => setDisablePw(e.target.value)} data-testid="totp-disable-pw" />
              </Field>
              <Field label="Code TOTP actuel (6 chiffres)">
                <input inputMode="numeric" maxLength={6} required value={disableCode} onChange={(e) => setDisableCode(e.target.value)} data-testid="totp-disable-code" />
              </Field>
              <button type="submit" className="danger" disabled={busy} data-testid="totp-disable-btn">
                Désactiver la 2FA
              </button>
            </form>
          )}
        </section>

        <section className="card">
          <h3>Changer le mot de passe</h3>
          {st && st.password_policy.length > 0 && (
            <ul className="muted" style={{ fontSize: 12, paddingLeft: 18 }}>
              {st.password_policy.map((rule, i) => <li key={i}>{rule}</li>)}
            </ul>
          )}
          <form onSubmit={onChangePassword} data-testid="change-pw-form">
            <Field label="Mot de passe actuel">
              <input type="password" required value={curPw} onChange={(e) => setCurPw(e.target.value)} data-testid="pw-current" />
            </Field>
            <Field label="Nouveau mot de passe">
              <input type="password" required value={newPw} onChange={(e) => setNewPw(e.target.value)} data-testid="pw-new" />
            </Field>
            <Field label="Confirmer le nouveau mot de passe">
              <input type="password" required value={confirmPw} onChange={(e) => setConfirmPw(e.target.value)} data-testid="pw-confirm" />
            </Field>
            <button type="submit" className="primary" disabled={busy} data-testid="pw-submit">
              Mettre à jour le mot de passe
            </button>
          </form>
        </section>
      </div>
    </div>
  );
}
