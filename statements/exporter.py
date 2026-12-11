"""Official liasse fiscale / Simpl-IS export. NOT IMPLEMENTED: the DGI Simpl-IS XML specification and the cell mappings
of the 18 liasse tables were not provided (docs/OPEN_QUESTIONS.md Q22/Q23). Interface kept so that a real exporter can
be dropped in without touching the rest of the module. Nothing here invents an official format."""


class SimplIsExporter:
    def export(self, company, fiscal_year):
        raise NotImplementedError(
            "Export Simpl-IS / liasse fiscale : format officiel non fourni (schéma XML, tableaux et cellules de la "
            "liasse). Voir docs/OPEN_QUESTIONS.md Q22/Q23. En attendant, utilisez les exports PDF/Excel/CSV des états "
            "(Bilan, CPC, ESG...) et du résultat fiscal pour saisir la liasse manuellement.")
