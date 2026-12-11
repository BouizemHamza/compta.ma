# What this code changes vs. the original Cahier des Charges (and why)

| Spec | Here | Why |
|---|---|---|
| Payroll posts to 641 / 644 | Not hard-coded; account mapping will be configurable | 641/644 are French PCG numbers. In the CGNC personnel costs are in 617 (6171...). To be confirmed by the expert. |
| `accounting_entry_lines` had no TVA info | `EntryLine.tax_code` -> `TaxCode` (rate + kind) | TVA returns must be derivable from the ledger. |
| Tiers only as accounts / text copies | `ThirdParty` (ICE, IF, payment term, account) | One source of truth for TVA, RAS, délais de paiement. |
| `CHECK debit>0 OR credit>0` | exactly one side > 0 | A line with both sides is ambiguous. |
| Balance not enforced by DB | Deferred constraint trigger on PostgreSQL | An unbalanced validated entry must be impossible, even via raw SQL. |
| `is_validated` boolean only | DRAFT/VALIDATED + immutability triggers + gapless number per journal/year | Legal chronological numbering; tamper-resistance. |
| Fixed calendar fiscal year | Free start/end dates, overlap check | First exercise may be 6-24 months. |
| User role per company only | + `CabinetMembership` | A cabinet with 300 dossiers cannot have 300 rows per user. |
| Audit trail promised, no table | `AuditLog` (append-only, trigger-enforced) | Section 4.2 of the spec. |
| Lettering = a code on the line | `LetteringGroup` + balance check | Needed for multi-period lettering and écarts de règlement. |
| Idempotent posting not specified | unique `(company, source_module, source_ref)` | Re-running a payroll must not double-post. |

## Still to design (not in code yet)
PAIE: dated legal parameter tables, payslip lines, employer contributions, contracts, leave, solde de tout compte.
TAX: account -> liasse cell mapping, TVA by encaissement vs débit, délais de paiement derivation, RAS.
Platform: per-company backup/restore, RLS policies, e-invoicing (UBL), data-protection (CNDP) review.
