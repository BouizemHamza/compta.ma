"""OCR / invoice extraction behind a clean interface.
Default: ManualOcrEngine (no-op; accountant types fields on the side-by-side form).
Optional: TesseractOcrEngine (requires optional pytesseract + Pillow; feature-flagged by setting).
External paid APIs are NEVER called without explicit user configuration (placeholder setting only)."""
import io
import re
from dataclasses import asdict, dataclass, field

from django.conf import settings

from ledger.errors import LedgerError


@dataclass
class ExtractedInvoice:
    supplier_name: str = ""
    ice: str = ""
    identifiant_fiscal: str = ""
    invoice_number: str = ""
    invoice_date: str = ""
    due_date: str = ""
    ht: str = ""
    tva_lines: list = field(default_factory=list)  # [{"rate": "20.00", "base": "1000.00", "tva": "200.00"}]
    ttc: str = ""
    currency: str = "MAD"
    confidence: dict = field(default_factory=dict)  # field_name -> 0.0..1.0
    engine: str = "manual"
    raw_text: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class OcrEngine:
    name = "base"

    def extract(self, document, raw_bytes: bytes) -> ExtractedInvoice:  # pragma: no cover - interface
        raise NotImplementedError


class ManualOcrEngine(OcrEngine):
    """Default no-op engine: returns an empty structure for side-by-side manual entry."""

    name = "manual"

    def extract(self, document, raw_bytes: bytes) -> ExtractedInvoice:
        return ExtractedInvoice(engine=self.name, confidence={})


class TesseractOcrEngine(OcrEngine):
    """Optional local OCR via pytesseract (NOT a hard dependency; enabled only via setting)."""

    name = "tesseract"

    def extract(self, document, raw_bytes: bytes) -> ExtractedInvoice:
        try:
            import pytesseract  # type: ignore
            from PIL import Image  # type: ignore
        except ImportError:
            raise LedgerError("Tesseract/pytesseract n'est pas installé sur ce serveur : utilisez la saisie manuelle.")
        try:
            img = Image.open(io.BytesIO(raw_bytes))
            text = pytesseract.image_to_string(img, lang="fra")
        except Exception as e:
            raise LedgerError(f"Échec OCR Tesseract : {e}")
        return parse_ocr_text(text, engine_name=self.name)


def parse_ocr_text(text: str, engine_name: str = "tesseract") -> ExtractedInvoice:
    """Best-effort regex heuristics on OCR text (always editable by the accountant, never trusted blindly)."""
    out = ExtractedInvoice(engine=engine_name, raw_text=text[:4000])
    m_ice = re.search(r"\b(\d{15})\b", text)
    if m_ice:
        out.ice = m_ice.group(1)
        out.confidence["ice"] = 0.75
    m_date = re.search(r"\b(\d{2})[/-](\d{2})[/-](20\d{2})\b", text)
    if m_date:
        out.invoice_date = f"{m_date.group(3)}-{m_date.group(2)}-{m_date.group(1)}"
        out.confidence["invoice_date"] = 0.70
    m_inv = re.search(r"\b(?:Facture(?:\s*N[°o]?)?|N[°o])\s*[:#]?\s*([A-Z0-9][A-Z0-9/_-]{2,29})", text, re.IGNORECASE)
    if m_inv:
        out.invoice_number = m_inv.group(1)
        out.confidence["invoice_number"] = 0.65
    return out


def get_ocr_engine(mode: str | None = None) -> OcrEngine:
    chosen = (mode or getattr(settings, "INEO_OCR_ENGINE", "manual") or "manual").strip().upper()
    if chosen == "TESSERACT":
        return TesseractOcrEngine()
    if chosen == "EXTERNAL":
        raise LedgerError("Aucun fournisseur OCR externe n'est configuré (désactivé par sécurité).")
    return ManualOcrEngine()
