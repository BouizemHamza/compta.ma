/** Lightweight FR / AR (RTL) dictionary & document direction helper. */
export type Lang = "fr" | "ar";
export type Dir = "ltr" | "rtl";

export function dirFor(lang: Lang): Dir {
  return lang === "ar" ? "rtl" : "ltr";
}

export function normalizeLang(raw: string | null | undefined): Lang {
  return raw === "ar" ? "ar" : "fr";
}

export function applyDocumentLang(lang: Lang): void {
  if (typeof document === "undefined") return;
  document.documentElement.lang = lang;
  document.documentElement.dir = dirFor(lang);
}

/** Map of French labels/keys to Arabic equivalents. Any unknown key falls back to its French text. */
export const AR_LABELS: Record<string, string> = {
  // Navigation sections & items
  "Accueil": "الرئيسية",
  "Tableau de bord": "لوحة القيادة",
  "Vue cabinet": "لوحة المكتب",
  "Comptabilité": "المحاسبة",
  "Saisie des écritures": "إدخال القيود",
  "Écritures": "القيود المحاسبية",
  "Balance générale": "ميزان المراجعة العام",
  "Grand livre": "دفتر الأستاذ",
  "Journaux": "اليوميات",
  "Balance âgée": "ميزان الأعمار",
  "Justificatif de solde": "تبرير الأرصدة",
  "Lettrage": "المطابقة (Lettrage)",
  "Rapprochement bancaire": "التقارب البنكي",
  "Immobilisations": "الأصول الثابتة",
  "Analytique": "المحاسبة التحليلية",
  "Devises & réévaluation": "العملات وإعادة التقييم",
  "Paramètres": "الإعدادات",
  "Société": "الشركة",
  "Exercices": "السنوات المالية",
  "Plan comptable": "المخطط المحاسبي",
  "Tiers": "العملاء والموردون",
  "Codes TVA": "رموز الضريبة على القيمة المضافة",
  "Paramètres comptables": "إعدادات المحاسبة",
  "Utilisateurs & rôles": "المستخدمون والأدوار",
  "Sécurité & 2FA": "الأمان والتحقق الثنائي",
  "Sauvegarde & restauration": "النسخ الاحتياطي والاستعادة",
  "TVA": "الضريبة على القيمة المضافة",
  "Déclarations TVA": "التصريحات الضريبية (TVA)",
  "Factures (TVA seule)": "الفواتير (وضع TVA فقط)",
  "Paramètres TVA": "إعدادات TVA",
  "États financiers": "القوائم المالية",
  "Bilan": "الميزانية",
  "CPC": "حساب العائدات والتكاليف",
  "ESG": "جدول أرصدة التسيير",
  "Tableau de financement": "جدول التمويل",
  "Résultat fiscal": "النتيجة الجبائية",
  "État ventes / achats (ICE)": "بيان المبيعات والمشتريات (ICE)",
  "Modèles d'états": "نماذج القوائم",
  "Paie": "الأجور والرواتب",
  "Salariés": "الأجراء",
  "Variables & calcul": "المتغيرات والاحتساب",
  "Bulletins": "كشوف الأجور",
  "Paramètres légaux": "الإعدادات القانونية",
  "INEO": "INEO — الفوترة المسبقة",
  "Boîte de réception": "صندوق الوارد",
  "Pièces en attente": "الوثائق المعلقة",
  "Paramètres INEO": "إعدادات INEO",

  // Shell & Accessibility
  "Aller au contenu principal": "الانتقال إلى المحتوى الرئيسي",
  "Navigation principale": "القائمة الرئيسية",
  "Exercice": "السنة المالية",
  "Déconnexion": "تسجيل الخروج",
  "Chargement…": "جاري التحميل…",
  "ouvert": "مفتوحة",
  "clôturé": "مغلقة",
  "clôture provisoire": "إغلاق مؤقت",
  "clos": "مغلقة",
  "bientôt": "قريباً",

  // Login & 2FA
  "Comptabilité · TVA · États financiers · Paie · INEO": "المحاسبة · الضريبة · القوائم المالية · الأجور · INEO",
  "Email": "البريد الإلكتروني",
  "Mot de passe": "كلمة المرور",
  "Se connecter": "تسجيل الدخول",
  "Connexion…": "جاري الدخول…",
  "Vérification 2FA": "التحقق الثنائي (2FA)",
  "Code TOTP (6 chiffres)": "رمز التحقق (6 أرقام)",
  "Vérifier": "تحقق",
  "Vérification…": "جاري التحقق…",
  "Retour": "رجوع",

  // Home Dashboard
  "Nouvelle écriture": "قيد جديد",
  "Balance": "الميزان",
  "Produits": "العائدات",
  "Charges": "التكاليف",
  "Résultat": "النتيجة",
  "Produits − charges": "العائدات − التكاليف",
  "Trésorerie": "الخزينة",
  "Comptes de classe 5": "حسابات الصنف 5",
  "Activité mensuelle": "النشاط الشهري",
  "Trésorerie cumulée": "الخزينة المتراكمة",

  // Cabinet Dashboard
  "Tableau de bord cabinet": "لوحة قيادة المكتب",
  "Date de référence": "تاريخ المرجع",
  "Actualiser": "تحديث",
  "Dossiers suivis": "الملفات المتابعة",
  "Pièces INEO en attente": "وثائق INEO المعلقة",
  "Écritures en brouillon": "القيود المسودة",
  "Échéances TVA à traiter": "مواعيد TVA للمعالجة",
  "Paies du mois en cours": "أجور الشهر الجاري",
  "Dossiers à traiter uniquement": "الملفات التي تتطلب معالجة فقط",
  "Pièces INEO": "وثائق INEO",
  "Brouillons": "المسودات",
  "Échéance TVA": "أجل TVA",
  "Paie du mois": "أجر الشهر",
  "Accès rapide": "وصول سريع",
  "Ouvrir": "فتح",
  "Restreint": "مقيد",

  // Saisie / Entries / Balance
  "Journal": "اليومية",
  "Date": "التاريخ",
  "N° pièce": "رقم الوثيقة",
  "Libellé": "البيان",
  "Compte": "الحساب",
  "Intitulé": "تسمية الحساب",
  "Débit": "مدين",
  "Crédit": "دائن",
  "Solde débiteur": "رصيد مدين",
  "Solde créditeur": "رصيد دائن",
  "Échéance": "تاريخ الاستحقاق",
  "Code TVA": "رمز TVA",
  "Enregistrer le brouillon (Ctrl+S)": "حفظ كمسودة (Ctrl+S)",
  "Valider (Ctrl+Entrée)": "اعتماد القيد (Ctrl+Enter)",
  "Vider": "مسح",
  "Totaux": "المجاميع",
  "Total": "المجموع",
  "Classe": "الصنف",
  "Toutes": "الكل",
  "Exporter CSV": "تصدير CSV",
  "Statut": "الحالة",
  "Brouillon": "مسودة",
  "Validée": "معتمد",
  "Valider": "اعتماد",
  "Modifier": "تعديل",
  "Supprimer": "حذف",
  "Actions": "إجراءات",

  // Client Portal
  "Compta MA — Portail client": "Compta MA — بوابة العميل",
  "Déposer vos pièces comptables": "إيداع وثائقكم المحاسبية",
  "Mes pièces déposées": "وثائقي المودعة",
};

export function translate(lang: Lang, frText: string): string {
  if (lang === "fr") return frText;
  return AR_LABELS[frText] ?? frText;
}
