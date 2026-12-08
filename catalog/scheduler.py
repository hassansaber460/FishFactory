"""
Automatic exchange-rate sync + daily review, without extra dependencies.

* Periodic sync: a daemon thread (runserver, EXCHANGE_RATE_AUTO_SYNC=True) or
  `python manage.py run_exchange_rate_scheduler` (production, own process)
  syncs every EXCHANGE_RATE_SYNC_INTERVAL_HOURS (default 6, minimum 1).
* On-demand sync: request_sync() is called when a new Currency is added
  (see catalog/signals.py). Several requests in a burst are coalesced into one
  provider call, and a request that arrives while a sync is running triggers
  one more run afterwards, so no new currency is missed.
* Daily review: after a sync, once per UTC day, review_exchange_rates() logs
  currencies with no / stale / abnormally changed rates.

Running in several processes is harmless: rows are append-only and an existing
rate for the provider's timestamp is skipped.
"""

import logging
import threading

from django.conf import settings
from django.db import connections
from django.utils import timezone

from catalog.services.exchange_rates import ExchangeRateSyncError, sync_exchange_rates
from catalog.services.rate_review import review_exchange_rates

logger = logging.getLogger("catalog.exchange_rates")
if not logger.handlers:  # make INFO visible in the runserver console
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("[%(asctime)s] %(name)s: %(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False

_lock = threading.Lock()
_thread = None            # periodic daemon thread
_timer = None             # pending / running on-demand job
_running = False          # the on-demand job is inside run_once()
_pending = False          # a request arrived while it was running -> run once more
_last_review_date = None  # UTC date of the last completed review


def get_interval_seconds():
    hours = getattr(settings, "EXCHANGE_RATE_SYNC_INTERVAL_HOURS", 6)
    try:
        hours = float(hours)
    except (TypeError, ValueError):
        hours = 6.0
    return max(hours, 1.0) * 3600  # the free provider updates daily; never hammer it


def _review_if_due():
    """Run the review at most once per UTC day. Never raises."""
    global _last_review_date
    today = timezone.now().date()
    if _last_review_date == today:
        return
    try:
        result = review_exchange_rates()
    except ExchangeRateSyncError as exc:
        logger.warning("تعذرت مراجعة أسعار الصرف: %s", exc)
        return
    except Exception:
        logger.exception("خطأ غير متوقع أثناء مراجعة أسعار الصرف")
        return
    _last_review_date = today
    if result.ok:
        logger.info("مراجعة أسعار الصرف اليومية: سليمة (%s عملة).", result.checked)
    else:
        logger.warning("مراجعة أسعار الصرف اليومية: %s ملاحظة.", len(result.issues))
        for issue in result.issues:
            logger.warning("  - %s", issue)


def run_once():
    """One sync attempt followed by the daily review. Never raises."""
    try:
        result = sync_exchange_rates()
    except ExchangeRateSyncError as exc:
        logger.warning("تعذرت مزامنة أسعار الصرف: %s", exc)
    except Exception:  # e.g. tables not migrated yet, database locked
        logger.exception("خطأ غير متوقع أثناء مزامنة أسعار الصرف")
    else:
        logger.info(
            "أسعار الصرف: أُضيف %s | موجود مسبقاً %s | غير متوفر %s | غير صالح %s | سريان %s UTC",
            result.created, result.skipped, result.missing, result.invalid,
            result.effective_at.strftime("%Y-%m-%d %H:%M"),
        )
        for warning in result.warnings:
            logger.warning(warning)
    try:
        _review_if_due()
    finally:
        connections.close_all()  # threads must not leak DB connections


def run_forever(initial_delay=10, stop_event=None):
    stop_event = stop_event or threading.Event()
    stop_event.wait(initial_delay)  # let the server finish booting
    while not stop_event.is_set():
        run_once()
        stop_event.wait(get_interval_seconds())


def start_background_thread():
    """Start the periodic daemon thread once per process. True if started."""
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return False
        _thread = threading.Thread(target=run_forever, name="exchange-rate-sync", daemon=True)
        _thread.start()
        return True


# --------------------------------------------------------------------------
# On-demand sync (new currency)
# --------------------------------------------------------------------------
def _on_demand_job():
    global _timer, _pending, _running
    while True:
        with _lock:
            _running = True
            _pending = False
        run_once()
        with _lock:
            _running = False
            if not _pending:
                _timer = None
                return


def request_sync(delay=3):
    """
    Ask for a sync soon. Returns True if a new job was scheduled, False if one
    is already scheduled/running (in that case it will run once more afterwards).
    """
    global _timer, _pending
    with _lock:
        if _timer is not None:
            if _running:  # during the start-up delay the job will include this request anyway
                _pending = True
            return False
        _timer = threading.Timer(delay, _on_demand_job)
        _timer.name = "exchange-rate-on-demand"
        _timer.daemon = True
        _timer.start()
        return True