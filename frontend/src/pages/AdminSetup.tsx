import { FormEvent, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { useApp } from "../AppContext";
import { useDesktop } from "../components/DesktopGate";

export default function AdminSetup() {
  const { completeSetup } = useApp();
  const { desktopMode, activeUrl, openSettings } = useDesktop();
  const navigate = useNavigate();

  const [companyName, setCompanyName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    if (password !== confirmPassword) {
      setError("Les mots de passe ne correspondent pas.");
      return;
    }
    setBusy(true);
    try {
      const res = await api<{ created: boolean; email: string }>("/auth/setup/", {
        method: "POST",
        body: {
          company_name: companyName.trim(),
          email: email.trim(),
          password,
        },
      });
      completeSetup(res.email || email.trim());
      navigate("/login", { replace: true });
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="center">
      <form className="card login" onSubmit={submit} data-testid="admin-setup-form">
        <h1>Créer votre compte administrateur</h1>
        <p className="muted">
          Première utilisation — créez votre société et le compte administrateur principal pour démarrer.
        </p>
        <label>
          Raison sociale de la société
          <input
            type="text"
            autoFocus
            required
            placeholder="Ex. Cabinet Atlas SARL"
            value={companyName}
            onChange={(e) => setCompanyName(e.target.value)}
            data-testid="setup-company-name"
          />
        </label>
        <label>
          Email administrateur
          <input
            type="email"
            required
            placeholder="admin@exemple.ma"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            data-testid="setup-email"
          />
        </label>
        <label>
          Mot de passe
          <input
            type="password"
            required
            minLength={10}
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            data-testid="setup-password"
          />
          <span className="muted small">Minimum 10 caractères, avec majuscule, minuscule, chiffre et caractère spécial.</span>
        </label>
        <label>
          Confirmer le mot de passe
          <input
            type="password"
            required
            minLength={10}
            autoComplete="new-password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            data-testid="setup-password-confirm"
          />
        </label>
        {error && <div className="error" role="alert">{error}</div>}
        <button className="primary" type="submit" disabled={busy} data-testid="setup-submit">
          {busy ? "Création en cours…" : "Créer le compte administrateur"}
        </button>
        {desktopMode && (
          <div className="desktop-login-foot">
            <span className="muted small">Serveur : <code>{activeUrl}</code></span>
            <button type="button" className="link small" onClick={openSettings} data-testid="setup-change-connection">
              Modifier les paramètres de connexion
            </button>
          </div>
        )}
      </form>
    </div>
  );
}
