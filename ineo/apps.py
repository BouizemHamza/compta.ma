from django.apps import AppConfig


class IneoConfig(AppConfig):
    name = "ineo"

    def ready(self):
        from . import signals  # noqa: F401
