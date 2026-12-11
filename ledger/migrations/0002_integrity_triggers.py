"""Database-level guarantees (PostgreSQL). The Python layer enforces the same rules with friendly
errors; these triggers make them hold even for raw SQL, imports, or a buggy future module.

1. A validated entry can never be changed or deleted.
2. Lines of a validated entry can never be added/removed/changed (only lettering columns may change).
3. An entry cannot become VALIDATED unless it has >= 2 lines and debit = credit (checked at commit)."""
from django.db import migrations

CREATE = """
CREATE OR REPLACE FUNCTION ledger_entry_guard() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'VALIDATED' THEN
        RAISE EXCEPTION 'validated entry % is immutable (% not allowed)', OLD.id, TG_OP;
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;
CREATE TRIGGER ledger_entry_guard BEFORE UPDATE OR DELETE ON ledger_entry
    FOR EACH ROW EXECUTE FUNCTION ledger_entry_guard();

CREATE OR REPLACE FUNCTION ledger_entryline_guard() RETURNS trigger AS $$
DECLARE st text; eid uuid;
BEGIN
    IF TG_OP = 'INSERT' THEN eid := NEW.entry_id; ELSE eid := OLD.entry_id; END IF;
    SELECT status INTO st FROM ledger_entry WHERE id = eid;
    IF st = 'VALIDATED' THEN
        IF TG_OP = 'UPDATE' AND
           ROW(NEW.entry_id, NEW.company_id, NEW.account_id, NEW.third_party_id, NEW.debit, NEW.credit,
               NEW.label, NEW.due_date, NEW.tax_code_id, NEW.currency_code, NEW.exchange_rate, NEW.foreign_amount)
           IS NOT DISTINCT FROM
           ROW(OLD.entry_id, OLD.company_id, OLD.account_id, OLD.third_party_id, OLD.debit, OLD.credit,
               OLD.label, OLD.due_date, OLD.tax_code_id, OLD.currency_code, OLD.exchange_rate, OLD.foreign_amount)
        THEN
            RETURN NEW;  -- only lettering columns changed
        END IF;
        RAISE EXCEPTION 'lines of validated entry % are immutable (% not allowed)', eid, TG_OP;
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;
CREATE TRIGGER ledger_entryline_guard BEFORE INSERT OR UPDATE OR DELETE ON ledger_entryline
    FOR EACH ROW EXECUTE FUNCTION ledger_entryline_guard();

CREATE OR REPLACE FUNCTION ledger_entry_balanced() RETURNS trigger AS $$
DECLARE d numeric; c numeric; n int;
BEGIN
    SELECT COALESCE(SUM(debit), 0), COALESCE(SUM(credit), 0), COUNT(*) INTO d, c, n
      FROM ledger_entryline WHERE entry_id = NEW.id;
    IF n < 2 OR d <> c THEN
        RAISE EXCEPTION 'entry % cannot be validated: % line(s), debit % <> credit %', NEW.id, n, d, c;
    END IF;
    RETURN NULL;
END $$ LANGUAGE plpgsql;
CREATE CONSTRAINT TRIGGER ledger_entry_balanced AFTER INSERT OR UPDATE ON ledger_entry
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.status = 'VALIDATED')
    EXECUTE FUNCTION ledger_entry_balanced();
"""
DROP = """
DROP TRIGGER IF EXISTS ledger_entry_balanced ON ledger_entry;
DROP TRIGGER IF EXISTS ledger_entryline_guard ON ledger_entryline;
DROP TRIGGER IF EXISTS ledger_entry_guard ON ledger_entry;
DROP FUNCTION IF EXISTS ledger_entry_balanced();
DROP FUNCTION IF EXISTS ledger_entryline_guard();
DROP FUNCTION IF EXISTS ledger_entry_guard();
"""


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(CREATE, params=None)


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(DROP, params=None)


class Migration(migrations.Migration):
    dependencies = [("ledger", "0001_initial"), ("core", "0002_auditlog_append_only")]
    operations = [migrations.RunPython(forwards, backwards)]
