"""
python manage.py run_exchange_rate_scheduler

Long-lived foreground process that syncs exchange rates every
EXCHANGE_RATE_SYNC_INTERVAL_HOURS (default 6). Run it under systemd/supervisor
in production. Stop with Ctrl+C.
"""

from django.core.management.base import BaseCommand

from catalog.scheduler import get_interval_seconds, run_forever


class Command(BaseCommand):
    help = "يشغّل مزامنة أسعار الصرف تلقائياً بشكل دوري (عملية دائمة)."

    def handle(self, *args, **options):
        self.stdout.write(
            f"بدأت المزامنة الدورية كل {get_interval_seconds() / 3600:g} ساعة. أوقفها بـ Ctrl+C."
        )
        try:
            run_forever(initial_delay=0)
        except KeyboardInterrupt:
            self.stdout.write("تم الإيقاف.")
