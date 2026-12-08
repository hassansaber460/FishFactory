"""
python manage.py review_exchange_rates [--base OMR] [--strict]

Read-only review: reports currencies with no rate, a stale rate, or an
abnormal change versus the previous rate. With --strict the exit code is 1
when any issue is found (handy for cron / monitoring).
"""

from django.core.management.base import BaseCommand, CommandError

from catalog.services.exchange_rates import ExchangeRateSyncError
from catalog.services.rate_review import review_exchange_rates


class Command(BaseCommand):
    help = "يراجع أسعار الصرف: عملات بلا سعر، أسعار قديمة، أو تغيّر مفاجئ كبير."

    def add_arguments(self, parser):
        parser.add_argument("--base", help="رمز العملة الأساسية. الافتراضي: is_base_currency.")
        parser.add_argument("--strict", action="store_true", help="إنهاء بخطأ إن وُجدت ملاحظات.")

    def handle(self, *args, **options):
        try:
            result = review_exchange_rates(options["base"])
        except ExchangeRateSyncError as exc:
            raise CommandError(str(exc))

        if result.ok:
            self.stdout.write(self.style.SUCCESS(f"سليمة: تمت مراجعة {result.checked} عملة مقابل {result.base}."))
            return
        for issue in result.issues:
            self.stderr.write(f"- {issue}")
        self.stdout.write(self.style.WARNING(f"{len(result.issues)} ملاحظة من {result.checked} عملة."))
        if options["strict"]:
            raise CommandError("توجد ملاحظات في أسعار الصرف.")
