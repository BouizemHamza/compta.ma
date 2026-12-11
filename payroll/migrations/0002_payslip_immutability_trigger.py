"""Database-level guarantee (PostgreSQL): validated payslips and their lines are immutable."""
from django.db import migrations

CREATE = """
CREATE OR REPLACE FUNCTION payroll_payslip_guard() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'VALIDATED' THEN
        RAISE EXCEPTION 'validated payslip % is immutable (% not allowed)', OLD.id, TG_OP;
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER payroll_payslip_guard BEFORE UPDATE OR DELETE ON payroll_payslip
    FOR EACH ROW EXECUTE FUNCTION payroll_payslip_guard();

CREATE OR REPLACE FUNCTION payroll_payslipline_guard() RETURNS trigger AS $$
DECLARE st text; pid uuid;
BEGIN
    IF TG_OP = 'INSERT' OR TG_OP = 'UPDATE' THEN
        pid := NEW.payslip_id;
        SELECT status INTO st FROM payroll_payslip WHERE id = pid;
        IF st = 'VALIDATED' THEN
            RAISE EXCEPTION 'lines of validated payslip % are immutable (% not allowed)', pid, TG_OP;
        END IF;
    END IF;
    IF TG_OP = 'UPDATE' OR TG_OP = 'DELETE' THEN
        pid := OLD.payslip_id;
        SELECT status INTO st FROM payroll_payslip WHERE id = pid;
        IF st = 'VALIDATED' THEN
            RAISE EXCEPTION 'lines of validated payslip % are immutable (% not allowed)', pid, TG_OP;
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER payroll_payslipline_guard BEFORE INSERT OR UPDATE OR DELETE ON payroll_payslipline
    FOR EACH ROW EXECUTE FUNCTION payroll_payslipline_guard();
"""

DROP = """
DROP TRIGGER IF EXISTS payroll_payslipline_guard ON payroll_payslipline;
DROP TRIGGER IF EXISTS payroll_payslip_guard ON payroll_payslip;
DROP FUNCTION IF EXISTS payroll_payslipline_guard();
DROP FUNCTION IF EXISTS payroll_payslip_guard();
"""


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(CREATE, params=None)


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(DROP, params=None)


class Migration(migrations.Migration):
    dependencies = [("payroll", "0001_initial")]
    operations = [migrations.RunPython(forwards, backwards)]
