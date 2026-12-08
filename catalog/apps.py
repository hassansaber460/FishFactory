import os
import sys

from django.apps import AppConfig
from django.conf import settings


def _is_runserver_process():
    """True only in the process that actually serves requests under runserver."""
    if len(sys.argv) < 2 or sys.argv[1] != "runserver":
        return False
    # With the autoreloader, the serving process is the child with RUN_MAIN=true.
    return os.environ.get("RUN_MAIN") == "true" or "--noreload" in sys.argv


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "catalog"

    def ready(self):
        from . import signals  # noqa: F401  (registers the new-currency receiver)

        # Opt-in: EXCHANGE_RATE_AUTO_SYNC = True in settings.py
        if getattr(settings, "EXCHANGE_RATE_AUTO_SYNC", False) and _is_runserver_process():
            from .scheduler import start_background_thread

            start_background_thread()