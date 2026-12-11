"""Official social and tax declaration exporters (CNSS Damancom BDS, Simpl-IR État 9421).

NOT IMPLEMENTED: official file specifications were NOT provided (see docs/OPEN_QUESTIONS.md Q28/Q29).
Nothing here invents an official file format; the stubs raise a clear French error until the expert
supplies the official specifications."""


class CnssDamancomExporter:
    def export(self, company, period):
        raise NotImplementedError(
            "Export CNSS Damancom (BDS) : format officiel non fourni (cahier des charges EDI / structure du fichier "
            "BDS). Voir docs/OPEN_QUESTIONS.md Q28. Utilisez l'état récapitulatif et le journal de paie en attendant.")


class SimplIrExporter:
    def export(self, company, year):
        raise NotImplementedError(
            "Export Simpl-IR (État 9421) : format officiel non fourni (schéma XML DGI et codes champs). "
            "Voir docs/OPEN_QUESTIONS.md Q29. Utilisez l'état mensuel IR en attendant.")
