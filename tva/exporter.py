"""DGI Simpl-TVA export interface.

The official DGI XML schema/field names are NOT available (see
docs/OPEN_QUESTIONS.md). Nothing here invents an official format: the
stub raises a clear French error until the expert provides the spec.
Printable/internal exports go through ledger.exports instead.
"""
from django.core.exceptions import ValidationError


class TvaExporter:
    """Interface for the official DGI télé-déclaration file."""

    def export(self, declaration):  # pragma: no cover - stub by design
        raise ValidationError(
            "Export DGI (Simpl-TVA) indisponible : format officiel non fourni. "
            "Fournir la spécification DGI pour activer la télé-déclaration."
        )


def export_declaration(declaration):
    return TvaExporter().export(declaration)
