"""
Sync exchange rates automatically when a new Currency is added.

Opt-in: EXCHANGE_RATE_SYNC_ON_NEW_CURRENCY = True in settings.py.

* The job is scheduled with transaction.on_commit(), so it only runs if the
  currency was really saved, and runs in a background timer thread so the
  admin page is not blocked by the network call.
* Not triggered by loaddata (raw), by updates, or for the very first currency
  (there is nothing to convert it against yet).
* bulk_create() does not send post_save, so currencies added that way are
  picked up by the next periodic sync instead.
"""

from django.conf import settings
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from catalog.models import Currency
from catalog.scheduler import request_sync


@receiver(post_save, sender=Currency, dispatch_uid="core_sync_rates_for_new_currency")
def sync_rates_for_new_currency(sender, instance, created, raw=False, **kwargs):
    if raw or not created:
        return
    if not getattr(settings, "EXCHANGE_RATE_SYNC_ON_NEW_CURRENCY", False):
        return
    if not Currency.objects.exclude(pk=instance.pk).exists():
        return
    transaction.on_commit(request_sync)
