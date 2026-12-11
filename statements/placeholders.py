"""Loader for the PLACEHOLDER templates (tests/demo only). The production tables ship EMPTY."""
import json
from pathlib import Path

from .mapping import create_template
from .models import StatementTemplate

DATA = Path(__file__).parent / "data" / "placeholder_templates.json"


def load_placeholder_templates(company, kinds=None):
    """Creates the placeholder templates missing for the company (idempotent). Returns the list of created ones."""
    created = []
    for t in json.loads(DATA.read_text(encoding="utf-8"))["templates"]:
        if kinds and t["kind"] not in kinds:
            continue
        if StatementTemplate.objects.filter(company=company, kind=t["kind"], accounting_model=t["accounting_model"],
                                            valid_from=t["valid_from"]).exists():
            continue
        created.append(create_template(company, t, t["lines"]))
    return created
