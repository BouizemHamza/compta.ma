export interface User { id: string; email: string; name: string }
export interface Company { id: string; name: string; ice: string; permissions: string[] }
export interface FiscalYear { id: string; start_date: string; end_date: string; status: string }
export interface Account {
  id: string; code: string; label: string; type: string; is_reconcilable: boolean;
  default_analytic_section?: { id: string; code: string; label: string } | null;
}
export interface Journal { id: string; code: string; name: string; type: string }
export interface TaxCode { id: string; code: string; label: string; rate: string; kind: string }
export interface ThirdParty { id: string; name: string; kind: string; account_id: string | null; account_code: string }
export interface AnalyticSplitDto {
  section: string; section_code?: string; section_label?: string; axis_code?: string;
  amount: string; percentage?: string | null;
}
export interface EntryLineDto {
  id?: string; account: string; account_label: string; label: string; debit: string; credit: string;
  third_party: string | null; tax_code: string | null; due_date: string | null;
  currency_code?: string; exchange_rate?: string; foreign_amount?: string | null;
  analytic_splits?: AnalyticSplitDto[];
}
export interface EntryDto {
  id: string; number: number | null; status: "DRAFT" | "VALIDATED"; journal_id: string; journal_code: string;
  entry_date: string; description: string; document_ref: string; source_module: string; fiscal_year_id: string;
  total_debit: string; total_credit: string; lines_count: number | null;
  has_analytic?: boolean; has_fx?: boolean; lines?: EntryLineDto[];
}
export interface EntryPage { count: number; page: number; pages: number; results: EntryDto[] }
export interface TrialRow { code: string; label: string; debit: string; credit: string; solde_debiteur: string; solde_crediteur: string }
export interface TrialBalance { rows: TrialRow[]; totals: { debit: string; credit: string; solde_debiteur: string; solde_crediteur: string } }
export interface DashMonth { month: string; produits: string; charges: string; treasury: string }
export interface Dashboard {
  treasury: string; charges: string; produits: string; result: string; drafts: number; validated: number;
  months: DashMonth[]; top_charges: { code: string; label: string; amount: string }[];
  open_items: number; dotations_todo: number; fiscal_year_status: string;
}

export interface Page<T> { count: number; page: number; pages: number; results: T[] }
export interface AccountRow { id: string; code: string; label: string; class: number; type: string; is_reconcilable: boolean; is_active: boolean; used?: boolean; default_analytic_section?: string; default_analytic_section_code?: string }
export interface TierRow { id: string; kind: "CLIENT" | "FOURNISSEUR"; name: string; ice: string; identifiant_fiscal: string; payment_term_days: number; account_code: string; account_id: string; is_active: boolean }
export interface JournalRow { id: string; code: string; name: string; type: string; counterpart: string; used?: boolean }
export interface TaxCodeRow { id: string; code: string; label: string; rate: string; kind: string; account: string; valid_from: string | null; valid_to: string | null; is_active: boolean; used?: boolean }
export interface LedgerSettingsDto { result_profit_account: string; result_loss_account: string; client_account_prefix: string; supplier_account_prefix: string; tiers_suffix_width: number; lettering_tolerance: string; lettering_gain_account: string; lettering_loss_account: string; fx_conversion_asset_account: string; fx_conversion_liability_account: string }
export interface CompanyDto { name: string; legal_form: string; ice: string; identifiant_fiscal: string; registre_commerce: string; numero_cnss: string; patente: string; address: string; city: string; tva_regime: string; tva_periodicity: string; accounting_model: string; base_currency: string; tva_only: boolean }
export interface FiscalYearDetail { id: string; start_date: string; end_date: string; status: string; drafts: number; entries: number; result: string; closing_entry: string | null; opening_entry: string | null; next_year_id: string | null }
export interface ImportRow { line: number; action: "create" | "update" | "unchanged" | "error"; message: string; code?: string; label?: string; kind?: string; name?: string; changes?: string[] }
export interface ImportPreview { summary: Record<string, number>; rows: ImportRow[]; truncated: boolean }

export interface ReportColumn { key: string; label: string; type: "text" | "date" | "money" | "int" }
export type ReportRow = { _kind?: "group" | "opening" | "total"; entry_id?: string } & Record<string, string | number | undefined>;
export interface ReportDto {
  title: string; subtitle: string; columns: ReportColumn[]; rows: ReportRow[]; count: number; page: number; pages: number;
  totals: Record<string, string> | null; meta: Record<string, string>;
}

export interface LetterAccount { code: string; label: string; open: number; balance: string }
export interface LetterLine {
  id: string; entry_id: string; date: string; journal: string; number: number | null; piece: string; label: string;
  debit: string; credit: string; due_date: string | null; third_party: string; lettering: string; lettering_id: string; fiscal_year_id: string;
}
export interface LetterLines { count: number; page: number; pages: number; open_balance: string; results: LetterLine[] }
export interface LetterProposal {
  kind: "REFERENCE" | "AMOUNT" | "TOLERANCE"; account: string; third_party: string; debit: string; credit: string; diff: string;
  cross_year: boolean; line_ids: string[]; lines: { id: string; date: string; piece: string; label: string; debit: string; credit: string }[];
}
export interface BankConfig { id: string; account: string; account_label: string; journal: string; bank_name: string; column_mapping: Record<string, string>; is_active: boolean }
export interface StmtLine { id: string; date: string; value_date: string | null; label: string; reference: string; amount: string; match_id: string; entry_id: string }
export interface BankLedgerLine { id: string; entry_id: string; date: string; piece: string; label: string; net: string; number: number | null }
export interface BankProposal { statement_line: StmtLine; lines: BankLedgerLine[]; reasons: string[] }
export interface StmtPreview { summary: { new: number; duplicate: number; error: number; total: number }; rows: { line: number; action: string; date: string | null; label: string; reference: string; amount: string | null; message: string }[]; truncated: boolean }

export interface AssetFamilyDto { id: string; code: string; label: string; default_method: string; default_duration_years: number | null; asset_account: string; depreciation_account: string; expense_account: string; valid_from: string; valid_to: string | null; is_active: boolean; used: boolean }
export interface PlanLineDto { id: string; index: number; start: string; end: string; amount: string; cumulative: string; entry_id: string; status: "TODO" | "DRAFT" | "VALIDATED" }
export interface AssetDto { id: string; code: string; label: string; family_id: string; family: string; acquisition_date: string; in_service_date: string; acquisition_value: string; residual_value: string; method: string; duration_years: number; asset_account: string; depreciation_account: string; expense_account: string; status: "ACTIF" | "CEDE" | "REFORME"; disposal_date: string | null; disposal_price: string | null; purchase_entry_id: string; notes: string; validated_depreciation: string; locked: boolean; plan?: PlanLineDto[]; entry_id?: string }
export interface AssetSettingsDto { prorata_convention: string; prorata_choices: { value: string; label: string }[]; disposal_proceeds_account: string; disposal_nbv_account: string; disposal_receivable_account: string }
export interface DotationRowDto { line_id: string; asset_id: string; code: string; label: string; period_end: string; amount: string; status: "TODO" | "DRAFT" | "VALIDATED"; earlier_unposted: boolean; entry_id: string }
export interface DotationsDto { rows: DotationRowDto[]; total: string; created?: number; reused?: number }

export interface TvaDeclarationDto { id: string; period_start: string; period_end: string; regime: string; status: "DRAFT" | "VALIDATED" | "FILED"; collectee: string; deductible_charges: string; deductible_immos: string; credit_reported: string; tva_due: string; credit_carried: string; entry_id: string; validated_at: string | null; items?: TvaItemDto[] }
export interface TvaItemDto { id: string; kind: string; rate: string; document_date: string; document_ref: string; third_party_name: string; third_party_ice: string; base: string; tva_amount: string; fraction: string; source_entry_id: string; source_invoice_id: string }
export interface TvaPeriodDto { start: string; end: string; label: string; declaration: TvaDeclarationDto | null }
export interface TvaSettingsDto { account_due: string; account_credit: string; prorata_enabled: boolean }
export interface TvaProrataRateDto { year: number; percentage: string }
export interface TvaInvoiceDto { id: string; kind: "VENTE" | "ACHAT"; third_party_name: string; third_party_ice: string; third_party_if: string; number: string; invoice_date: string; ht: string; tax_code: string; rate: string; tva_amount: string; ttc: string; payment_date: string | null; payment_mode: string }

export interface AnalyticSectionDto { id: string; axis_id: string; axis_code: string; code: string; label: string; is_active: boolean }
export interface AnalyticAxisDto { id: string; code: string; label: string; is_active: boolean; sections: AnalyticSectionDto[] }
export interface VentilationKeyDto { id: string; axis_id: string; axis_code: string; code: string; label: string; is_active: boolean; lines: { section: string; section_code: string; section_label: string; percentage: string }[] }
export interface CurrencyDto { id: string; code: string; label: string; is_active: boolean }
export interface ExchangeRateDto { id: string; currency_id: string; currency: string; rate_date: string; rate: string; source: string }
export interface RevalPreviewDto {
  fiscal_year: string; as_of: string; rates: Record<string, string>; total_loss: string; total_gain: string;
  existing_entry_id: string | null;
  items: { line_id: string; entry_id: string; entry_date: string; document_ref: string; account: string; third_party: string; side: string; currency: string; foreign_amount: string; historical_rate: string; closing_rate: string; historical_mad: string; revalued_mad: string; latent_loss: string; latent_gain: string }[];
}
