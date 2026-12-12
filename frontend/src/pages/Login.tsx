import { FormEvent, useState } from "react";
import { useApp } from "../AppContext";

export default function Login() {
  const { login, verify2fa, lang, setLang, t } = useApp();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [step2fa, setStep2fa] = useState(false);
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      const res = await login(email, password);
      if (res.requires_2fa) {
        setStep2fa(true);
        setCode("");
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function submit2fa(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      await verify2fa(code);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const langBtn = (
    <button
      type="button"
      onClick={() => setLang(lang === "fr" ? "ar" : "fr")}
      data-testid="lang-toggle"
      aria-label={lang === "fr" ? "Passer en arabe (RTL)" : "Passer en français (LTR)"}
      style={{ alignSelf: "flex-end" }}
    >
      {lang === "fr" ? "العربية" : "FR"}
    </button>
  );

  if (step2fa) {
    return (
      <div className="center">
        <form className="card login" onSubmit={submit2fa} data-testid="login-2fa-form">
          {langBtn}
          <h1>{t("Vérification 2FA")}</h1>
          <p className="muted">Saisissez le code à 6 chiffres généré par votre application d'authentification pour <strong>{email}</strong>.</p>
          <label>
            {t("Code TOTP (6 chiffres)")}
            <input
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              autoFocus
              required
              maxLength={6}
              value={code}
              onChange={(e) => setCode(e.target.value)}
              data-testid="login-totp-input"
            />
          </label>
          {error && <div className="error" role="alert">{error}</div>}
          <div className="toolbar">
            <button className="primary" type="submit" disabled={busy} data-testid="login-totp-submit">
              {busy ? t("Vérification…") : t("Vérifier")}
            </button>
            <button type="button" onClick={() => { setStep2fa(false); setCode(""); setError(""); }}>
              {t("Retour")}
            </button>
          </div>
        </form>
      </div>
    );
  }

  return (
    <div className="center">
      <form className="card login" onSubmit={submit}>
        {langBtn}
        <h1>Compta MA</h1>
        <p className="muted">{t("Comptabilité · TVA · États financiers · Paie · INEO")}</p>
        <label>{t("Email")}<input type="email" autoFocus required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <label>{t("Mot de passe")}<input type="password" required value={password} onChange={(e) => setPassword(e.target.value)} /></label>
        {error && <div className="error" role="alert">{error}</div>}
        <button className="primary" disabled={busy}>{busy ? t("Connexion…") : t("Se connecter")}</button>
      </form>
    </div>
  );
}
