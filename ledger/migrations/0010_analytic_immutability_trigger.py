"""Database-level guarantee (PostgreSQL): analytic splits of a validated entry are immutable.
Python guards live in ledger/models.py (AnalyticSplit / AnalyticSplitQuerySet); this trigger
enforces the same invariant even against raw SQL, bulk imports, or a buggy future module."""
from django.db import migrations

CREATE = """
CREATE OR REPLACE FUNCTION ledger_analyticsplit_guard() RETURNS trigger AS $$
DECLARE st text; lid uuid;
BEGIN
    IF TG_OP = 'INSERT' OR TG_OP = 'UPDATE' THEN
        lid := NEW.entry_line_id;
        SELECT e.status INTO st
          FROM ledger_entryline l
          JOIN ledger_entry e ON e.id = l.entry_id
         WHERE l.id = lid;
        IF st = 'VALIDATED' THEN
            RAISE EXCEPTION 'analytic splits of validated entry line % are immutable (% not allowed)', lid, TG_OP;
        END IF;
    END IF;
    IF TG_OP = 'UPDATE' OR TG_OP = 'DELETE' THEN
        lid := OLD.entry_line_id;
        SELECT e.status INTO st
          FROM ledger_entryline l
          JOIN ledger_entry e ON e.id = l.entry_id
         WHERE l.id = lid;
        IF st = 'VALIDATED' THEN
            RAISE EXCEPTION 'analytic splits of validated entry line % are immutable (% not allowed)', lid, TG_OP;
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER ledger_analyticsplit_guard BEFORE INSERT OR UPDATE OR DELETE ON ledger_analyticsplit
    FOR EACH ROW EXECUTE FUNCTION ledger_analyticsplit_guard();
"""

DROP = """
DROP TRIGGER IF EXISTS ledger_analyticsplit_guard ON ledger_analyticsplit;
DROP FUNCTION IF EXISTS ledger_analyticsplit_guard();
"""


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(CREATE, params=None)


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(DROP, params=None)


class Migration(migrations.Migration):
    dependencies = [("ledger", "0009_step8_analytic_currency")]
    operations = [migrations.RunPython(forwards, backwards)]
