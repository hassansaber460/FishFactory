from functools import wraps
import time

from django.db import OperationalError, connection, transaction


def immediate_tx(fn):
    """Decorator executing `fn` via `run_in_immediate_tx`."""

    @wraps(fn)
    def _wrapped(*args, **kwargs):
        return run_in_immediate_tx(lambda: fn(*args, **kwargs))

    return _wrapped


def run_in_immediate_tx(fn, *, max_retries=5, base_delay=0.05):
    """
    Execute `fn()` inside an atomic transaction using SQLite's configured
    `transaction_mode = 'IMMEDIATE'` with bounded retry on lock contention.

    When already inside an open atomic block (e.g. TestCase or outer transaction),
    executes directly in a savepoint without retrying or re-issuing BEGIN IMMEDIATE.
    """
    if connection.in_atomic_block:
        with transaction.atomic():
            return fn()

    attempt = 0
    while True:
        try:
            with transaction.atomic():
                return fn()
        except OperationalError as exc:
            msg = str(exc).lower()
            if ("locked" in msg or "busy" in msg) and attempt < max_retries:
                attempt += 1
                time.sleep(base_delay * attempt)
                continue
            raise
