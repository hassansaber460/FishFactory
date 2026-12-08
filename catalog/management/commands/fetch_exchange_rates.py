"""
python manage.py fetch_exchange_rates [--base OMR] [--dry-run] [--timeout 15]

One-off sync (use with cron). The logic lives in catalog/services/exchange_rates.py.
"""

from django.core.management.base import BaseCommand, CommandError

from catalog.services.exchange_rates import ExchangeRateSyncError, sync_exchange_rates


class Command(BaseCommand):
    help = "يجلب أسعار الصرف من الإنترنت ويضيفها إلى جدول ExchangeRate (إضافة فقط)."

    def add_arguments(self, parser):
        parser.add_argument("--base", help="رمز العملة الأساسية. الافتراضي: is_base_currency.")
        parser.add_argument("--dry-run", action="store_true", help="عرض النتيجة بدون حفظ.")
        parser.add_argument("--timeout", type=int, default=15, help="مهلة الاتصال بالثواني.")

    def handle(self, *args, **options):
        try:
            result = sync_exchange_rates(
                options["base"], dry_run=options["dry_run"], timeout=options["timeout"]
            )
        except ExchangeRateSyncError as exc:
            raise CommandError(str(exc))

        for line in result.warnings:
            (self.stdout if line.startswith("[dry-run]") else self.stderr).write(f"- {line}")
        label = "ستُضاف" if options["dry_run"] else "أُضيفت"
        self.stdout.write(
            self.style.SUCCESS(
                f"{label} {result.created} سعراً | موجودة مسبقاً: {result.skipped} | "
                f"غير متوفرة: {result.missing} | غير صالحة: {result.invalid} | "
                f"سريان الأسعار: {result.effective_at:%Y-%m-%d %H:%M} UTC"
            )
        )
