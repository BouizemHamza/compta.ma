"""DGI export (Simpl-TVA XML or equivalent). NOT IMPLEMENTED: no official format was provided. See
docs/OPEN_QUESTIONS.md Q12/Q12c. Kept as an interface so a real exporter can be dropped in without touching the
rest of the TVA module."""


class TvaExporter:
    def export(self, declaration):
        raise NotImplementedError(
            "Export DGI (Simpl-TVA) non implémenté : le format officiel (XML, champs, version) ne nous a pas été "
            "fourni. Voir docs/OPEN_QUESTIONS.md Q12/Q12c. En attendant, utilisez l'impression PDF de la "
            "déclaration et le détail par ICE (export Excel/CSV) pour une saisie manuelle sur le portail SIMPL.")
