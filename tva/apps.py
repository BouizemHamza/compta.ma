from django.apps import AppConfig


class TvaConfig(AppConfig):
    name = "tva"
    verbose_name = "TVA"

    def ready(self):
        from . import signals  # noqa: F401
