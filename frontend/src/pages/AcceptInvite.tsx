import { FormEvent, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api";

export default function AcceptInvite() {
  const [params] = useSearchParams();
  const [token, setToken] = useState(params.get("token") ?? "");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [doneEmail, setDoneEmail] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    if (password !== confirm) {
      setError("Les deux mots de passe ne correspondent pas.");
      return;
    }
    setBusy(true);
    try {
      const res = await api<{ activated: boolean; email: string }>("/auth/accept-invite/", {
        method: "POST",
        body: { token, password, full_name: fullName },
      });
      setDoneEmail(res.email);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="center">
      <div className="card login" data-testid="accept-invite-page">
        <h1>Compta MA — Activation</h1>
        {doneEmail ? (
          <div>
            <div className="ok" role="status" data-testid="invite-activated">
              Compte <strong>{doneEmail}</strong> activé. Vous pouvez maintenant vous connecter.
            </div>
            <p style={{ marginTop: 12 }}>
              <Link className="btn primary" to="/" data-testid="go-login">Aller à la connexion</Link>
            </p>
          </div>
        ) : (
          <form onSubmit={submit}>
            <p className="muted">Choisissez votre mot de passe pour activer votre accès.</p>
            {!params.get("token") && (
              <label>Jeton d'invitation<input required value={token} onChange={(e) => setToken(e.target.value)} data-testid="accept-token" /></label>
            )}
            <label>Nom complet (optionnel)<input value={fullName} onChange={(e) => setFullName(e.target.value)} data-testid="accept-name" /></label>
            <label>Nouveau mot de passe<input type="password" required value={password} onChange={(e) => setPassword(e.target.value)} data-testid="accept-password" /></label>
            <label>Confirmer le mot de passe<input type="password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} data-testid="accept-confirm" /></label>
            {error && <div className="error" role="alert">{error}</div>}
            <button className="primary" type="submit" disabled={busy} data-testid="accept-submit">
              {busy ? "Activation…" : "Activer mon compte"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
