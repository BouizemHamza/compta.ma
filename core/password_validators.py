"""Custom Django password complexity validator (French messages)."""
import re

from django.core.exceptions import ValidationError


class ComplexityPasswordValidator:
    """Require at least one uppercase letter, one lowercase letter, and one digit."""

    def validate(self, password, user=None):
        errors = []
        if not re.search(r"[A-Z]", password):
            errors.append("au moins une lettre majuscule")
        if not re.search(r"[a-z]", password):
            errors.append("au moins une lettre minuscule")
        if not re.search(r"\d", password):
            errors.append("au moins un chiffre")
        if errors:
            raise ValidationError(
                "Le mot de passe doit contenir " + ", ".join(errors) + ".",
                code="password_complexity",
            )

    def get_help_text(self):
        return "Votre mot de passe doit contenir au moins 10 caractères, une majuscule, une minuscule et un chiffre."
