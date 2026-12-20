import { createContext, useCallback, useContext, useEffect, useMemo, useState, ReactNode } from "react";
import { api, setUnauthorizedHandler } from "./api";
import { useDesktop } from "./components/DesktopGate";
import { WRITE_PERMISSIONS } from "./lib/desktop";
import { applyDocumentLang, Dir, dirFor, Lang, translate } from "./lib/i18n";
import type { Company, FiscalYear, User } from "./types";

interface Ctx {
  user: User | null;
  ready: boolean;
  needsSetup: boolean;
  setupEmail: string;
  completeSetup: (email: string) => void;
  companies: Company[];
  company: Company | null;
  fiscalYears: FiscalYear[];
  fiscalYear: FiscalYear | null;
  lang: Lang;
  dir: Dir;
  setLang: (l: Lang) => void;
  t: (frText: string) => string;
  can: (perm: string) => boolean;
  setCompanyId: (id: string) => void;
  setFiscalYearId: (id: string) => void;
  login: (email: string, password: string) => Promise<{ requires_2fa: boolean }>;
  verify2fa: (code: string) => Promise<void>;
  logout: () => Promise<void>;
  refreshYears: () => Promise<void>;
}

const C = createContext<Ctx | null>(null);
export const useApp = () => {
  const v = useContext(C);
  if (!v) throw new Error("AppProvider manquant");
  return v;
};

const store = {
  get(k: string) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k: string, v: string) { try { localStorage.setItem(k, v); } catch { /* storage unavailable */ } },
};

export function AppProvider({ children }: { children: ReactNode }) {
  const { licenseReadOnly } = useDesktop();
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const [needsSetup, setNeedsSetup] = useState(false);
  const [setupEmail, setSetupEmail] = useState("");
  const [companies, setCompanies] = useState<Company[]>([]);
  const [companyId, setCid] = useState<string | null>(store.get("companyId"));
  const [fiscalYears, setYears] = useState<FiscalYear[]>([]);
  const [fyId, setFid] = useState<string | null>(store.get("fiscalYearId"));
  const lang: Lang = "fr";

  useEffect(() => { applyDocumentLang("fr"); }, []);
  const setLang = useCallback((_l: Lang) => { applyDocumentLang("fr"); }, []);

  useEffect(() => { setUnauthorizedHandler(() => { setUser(null); setCompanies([]); }); }, []);

  useEffect(() => {
    api<{ authenticated: boolean; user: User | null; needs_setup?: boolean }>("/auth/session/")
      .then((s) => {
        setUser(s.authenticated ? s.user : null);
        setNeedsSetup(Boolean(s.needs_setup));
      })
      .catch(() => setUser(null))
      .finally(() => setReady(true));
  }, []);

  useEffect(() => {
    if (!user) return;
    api<Company[]>("/companies/").then((list) => {
      setCompanies(list);
      setCid((cur) => (cur && list.some((c) => c.id === cur) ? cur : list[0]?.id ?? null));
    }).catch(() => setCompanies([]));
  }, [user]);

  const company = companies.find((c) => c.id === companyId) ?? null;
  const canRead = !!company && company.permissions.includes("read");
  const loadYears = useCallback(async (cid: string | null, allow: boolean) => {
    if (!cid || !allow) { setYears([]); return; }
    const ys = await api<FiscalYear[]>(`/companies/${cid}/fiscal-years/`);
    setYears(ys);
    setFid((cur) => (cur && ys.some((y) => y.id === cur) ? cur : ys[0]?.id ?? null));
  }, []);
  useEffect(() => { loadYears(companyId, canRead).catch(() => setYears([])); }, [companyId, canRead, loadYears]);

  const fiscalYear = fiscalYears.find((y) => y.id === fyId) ?? null;

  const completeSetup = useCallback((email: string) => {
    setNeedsSetup(false);
    setSetupEmail(email);
  }, []);

  const value = useMemo<Ctx>(() => ({
    user, ready, needsSetup, setupEmail, completeSetup, companies, company, fiscalYears, fiscalYear,
    lang, dir: dirFor(lang), setLang, t: (s) => translate(lang, s),
    can: (p) => {
      if (!company || !company.permissions.includes(p)) return false;
      if (licenseReadOnly && WRITE_PERMISSIONS.has(p)) return false;
      return true;
    },
    setCompanyId: (id) => { setCid(id); store.set("companyId", id); },
    setFiscalYearId: (id) => { setFid(id); store.set("fiscalYearId", id); },
    login: async (email, password) => {
      const r = await api<{ authenticated: boolean; requires_2fa?: boolean; user?: User }>("/auth/login/", { method: "POST", body: { email, password } });
      if (r.requires_2fa) return { requires_2fa: true };
      setUser(r.user ?? null);
      return { requires_2fa: false };
    },
    verify2fa: async (code) => {
      const r = await api<{ user: User }>("/auth/login/verify-2fa/", { method: "POST", body: { code } });
      setUser(r.user);
    },
    logout: async () => { await api("/auth/logout/", { method: "POST" }); setUser(null); setCompanies([]); },
    refreshYears: () => loadYears(companyId, canRead),
  }), [user, ready, needsSetup, setupEmail, completeSetup, companies, company, fiscalYears, fiscalYear, lang, setLang, companyId, canRead, loadYears, licenseReadOnly]);

  return <C.Provider value={value}>{children}</C.Provider>;
}
